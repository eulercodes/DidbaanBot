"""Bank SMS / notification text -> transactions.

Flow: the person pastes or forwards the message to the bot. Gemini reads it with a very short prompt and
answers with tiny JSON (amount, direction, date as printed, a short payee, and a number that picks a
category from the person's own list). Everything is checked here before it is used: the category number
must exist, the amount must be a number, the date must parse. Without a key, at the daily cap, or when
Gemini fails, a local best-effort reader still finds the amount and direction so the normal buttons can
finish the entry.

Privacy: card-number-like digit runs are masked before anything leaves the bot, and only the message text
itself is sent (no names from the sheet, no balances from the sheet; just the category list).
"""
import re
from collections import Counter

from didbaan import ai, config
from didbaan.util import fmt, norm, parse_amount, parse_date_info, today_j, trunc

MAX_CHARS = 1200

SYSTEM = (
    "Read bank SMS or app notifications (Persian or English). Reply with JSON only: "
    '{"t":[{"a":amount,"k":"e" or "i","d":date,"m":payee,"p":number}]}. '
    "a: the amount of the transaction itself, digits only, no separators. Not the balance, not fees unless the fee is the transaction. "
    "k: e = money out (purchase, withdrawal, transfer out, bill payment), i = money in (deposit, refund, salary). "
    "d: the date exactly as printed, with ASCII digits (for example 1405/08/12), or empty. "
    "m: payee or reason, at most 4 words, in the message's own language, or empty. "
    "p: the best matching number from the category list, or 0 if unsure. "
    'One item per transaction. Skip messages that are not transactions (codes, ads): reply {"t":[]}.'
)
SCHEMA = {"type": "OBJECT", "properties": {"t": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "a": {"type": "NUMBER"}, "k": {"type": "STRING"}, "d": {"type": "STRING"}, "m": {"type": "STRING"},
    "p": {"type": "INTEGER"}}, "required": ["a", "k"]}}}, "required": ["t"]}

_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){11,18}(?!\d)")


def mask(text):
    """Hides card-number-like digit runs (12 to 19 digits, spaces or dashes allowed) before sending."""
    t = norm(text)
    return _CARD.sub("####", t)


def looks_like_sms(text):
    """A plain message that probably is a bank notification: has a number of 3+ digits and some words."""
    t = norm(text)
    if not (12 <= len(t) <= 2000) or t.startswith("/"):
        return False
    return bool(re.search(r"\d[\d,.\u066c\u066b]{2,}", t)) and len(re.findall(r"[^\W\d_]{2,}", t)) >= 2


# -- the category list sent with the prompt ---------------------------------------------------------
def pair_list(cats):
    """Numbered 'Category/Sub' pairs for Expense and Income sub-categories. Returns (pairs, prompt_lines)."""
    pairs = [(c["cat"], c["sub"], c["type"]) for c in cats if c["type"] in ("Expense", "Income")]
    return pairs, "\n".join(f"{i}={c}/{s}" for i, (c, s, _) in enumerate(pairs, 1))


# -- using what the person logged before --------------------------------------------------------------
def learn_from_history(txs, limit=800):
    """payee text -> Counter of (category, sub, type), from the latest entries."""
    seen = {}
    for t in txs[-limit:]:
        d = str(t["desc"]).strip().lower()
        if len(d) >= 3:
            seen.setdefault(d, Counter())[(t["cat"], t["sub"], t["type"])] += 1
    return seen


def remembered(payee, seen):
    """The (cat, sub, type) the person used before for this payee, if any (exact match, then containment)."""
    p = (payee or "").strip().lower()
    if len(p) < 3:
        return None
    if p in seen:
        return seen[p].most_common(1)[0][0]
    for d, cnt in seen.items():
        if (len(d) >= 4 and d in p) or (len(p) >= 4 and p in d):
            return cnt.most_common(1)[0][0]
    return None


# -- date ---------------------------------------------------------------------------------------------
def read_date(raw):
    """(jalali 'yyyy-mm-dd', gregorian text or None) from a printed date, or today when there is none."""
    t = norm(raw or "")
    m = re.search(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", t)
    if m:
        info = parse_date_info(m.group(0))
        if info:
            return info
    return fmt(today_j()), None


# -- local reader (used when Gemini is not available) -----------------------------------------------------
OUT_WORDS = ("برداشت", "خرید", "پرداخت", "انتقال", "قبض", "کسر", "هزینه", "debit", "purchase", "spent",
             "withdraw", "paid", "payment", "charged", "sent")
IN_WORDS = ("واریز", "دریافت", "سپرده", "برگشت", "credit", "deposit", "received", "refund", "salary", "حقوق")
_AMOUNT_AFTER = re.compile(r"(?:مبلغ|مبلغ:|amount|amt|rs\.?|irr|ریال|تومان)?\s*[:\-]?\s*([+\-]?\d[\d,\u066c.]{2,})", re.I)


def local_parse(text):
    """Best effort without Gemini: the first plausible amount and a direction guess. Never guesses a category."""
    t = norm(text)
    low = t.lower()
    amount = None
    for m in re.finditer(r"(?:مبلغ|amount|amt|debit|credit|purchase|spent|برداشت|واریز|خرید|پرداخت)\D{0,12}"
                         r"(\d[\d,\u066c]{2,}(?:\.\d+)?)", t, re.I):
        amount = parse_amount(m.group(1))
        if amount:
            break
    if not amount:
        nums = [parse_amount(x) for x in re.findall(r"(?<![\d/:-])\d[\d,]{3,}(?![\d/:-])", mask(t))]
        nums = [n for n in nums if n]
        amount = nums[0] if nums else None
    if not amount:
        return []
    is_in = any(w in low for w in IN_WORDS)
    is_out = any(w in low for w in OUT_WORDS)
    kind = "i" if is_in and not is_out else "e"
    d, g = read_date(t)
    return [{"amount": _scale(amount), "ttype": "Income" if kind == "i" else "Expense", "date": d, "date_greg": g,
             "desc": "", "cat": None, "sub": None, "source": "local"}]


def _scale(a):
    v = a / config.SMS_AMOUNT_DIVISOR
    return int(v) if v == int(v) else round(v, 2)


# -- Gemini reader ---------------------------------------------------------------------------------------
def build_items(raw, pairs, seen):
    """Validates Gemini's JSON `{"t": [...]}` and turns it into transactions. Bad items are dropped."""
    out = []
    items = raw.get("t") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return out
    for it in items[:10]:
        if not isinstance(it, dict):
            continue
        try:
            a = float(it.get("a"))
        except (TypeError, ValueError):
            continue
        if not (a == a) or a <= 0 or a > 1e13:
            continue
        ttype = "Income" if str(it.get("k", "e")).lower().startswith("i") else "Expense"
        payee = trunc(re.sub(r"\s+", " ", str(it.get("m") or "")).strip(), 60)
        cat = sub = None
        mem = remembered(payee, seen)
        if mem and mem[2] == ttype:                          # what you logged before beats a guess
            cat, sub = mem[0], mem[1]
        else:
            try:
                p = int(it.get("p") or 0)
            except (TypeError, ValueError):
                p = 0
            if 1 <= p <= len(pairs) and pairs[p - 1][2] == ttype:
                cat, sub = pairs[p - 1][0], pairs[p - 1][1]
        d, g = read_date(it.get("d"))
        out.append({"amount": _scale(a), "ttype": ttype, "date": d, "date_greg": g, "desc": payee,
                    "cat": cat, "sub": sub, "source": "ai"})
    return out


async def parse(text, cats, txs, state, day, *, transport=None):
    """Returns (items, reason). `reason` explains an empty or degraded result:
    ok, no_key, cap, quota, error, blocked, none (Gemini found no transaction in the text)."""
    pairs, listing = pair_list(cats)
    seen = learn_from_history(txs)
    if not ai.allowed(state, "sms", day):
        return local_parse(text), ai.why_not(state, "sms", day)
    prompt = f"Categories:\n{listing}\n\nMessage:\n{mask(text)[:MAX_CHARS]}"
    ai.take(state, "sms", day)
    data, reason = await ai.ask(SYSTEM, prompt, models=config.GEMINI_PARSE_MODELS, json_mode=True, schema=SCHEMA,
                                max_tokens=600, temperature=0.0, total_timeout=25, transport=transport)
    if data is None:
        return local_parse(text), reason
    items = build_items(data, pairs, seen)
    return (items, ai.OK) if items else ([], "none")


def duplicate_of(item, txs):
    """An entry already in the sheet with the same date and amount (and type), if any."""
    amt = item["amount"] if item["ttype"] == "Income" else -item["amount"]
    for t in reversed(txs[-400:]):
        if t["date"] == item["date"] and abs(t["amount"] - amt) < 0.005:
            return t
    return None
