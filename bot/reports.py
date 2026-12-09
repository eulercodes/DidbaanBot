"""Numbers derived from a sheet snapshot (pure functions, no I/O)."""
from collections import Counter, defaultdict

from util import add_months, month_days, norm, parse_amount


def cat_types(snap):
    out = {}
    for c in snap["cats"]:
        out.setdefault(c["cat"], c["type"])
    return out


def cat_colors(snap):
    out = {}
    for c in snap["cats"]:
        out.setdefault(c["cat"], c["color"] or "6B7280")
    return out


def month_txs(snap, month):
    return [t for t in snap["txs"] if t["date"].startswith(month)]


OPENING = None      # money held before the first entry in the sheet; set by the bot from /balance (None = not set)


def set_opening(v):
    global OPENING
    OPENING = None if v is None else float(v)


def balance_at(snap, month_or_none=None, opening=None):
    """Opening balance plus every entry up to the end of `month` (all entries when None). None without an opening."""
    op = OPENING if opening is None else opening
    if op is None:
        return None
    return op + sum(t["amount"] for t in snap["txs"] if month_or_none is None or t["date"][:7] <= month_or_none)


def month_summary(snap, month):
    txs = month_txs(snap, month)
    by_type = defaultdict(float)
    spent = defaultdict(float)
    for t in txs:
        by_type[t["type"]] += t["amount"]
        spent[t["cat"]] -= t["amount"]
    types = cat_types(snap)
    usage = []
    for b in snap["budgets"]:
        if b["cat"] == "Income" or b["amount"] == 0:
            continue
        cap = abs(b["amount"])
        actual = spent.get(b["cat"], 0.0)
        usage.append({"cat": b["cat"], "actual": actual, "budget": cap, "pct": actual / cap,
                      "type": types.get(b["cat"], "Expense")})
    return {"month": month, "count": len(txs), "income": by_type.get("Income", 0.0),
            "expense": -by_type.get("Expense", 0.0), "debt": -by_type.get("Debt", 0.0),
            "savings": -by_type.get("Savings", 0.0), "net": sum(t["amount"] for t in txs),
            "spent": dict(spent), "usage": usage, "balance": balance_at(snap, month)}


def safe_to_spend(snap, today):
    month = f"{today.year:04d}-{today.month:02d}"
    s = month_summary(snap, month)
    cap = sum(u["budget"] for u in s["usage"] if u["type"] == "Expense")
    spent = sum(u["actual"] for u in s["usage"] if u["type"] == "Expense")
    days_left = max(1, month_days(today.year, today.month) - today.day + 1)
    left = cap - spent
    return {"cap": cap, "spent": spent, "left": left, "days_left": days_left,
            "per_day": max(0.0, left) / days_left, "pct": (spent / cap) if cap else 0.0}


def alerts_for(snap, month, cat):
    """Budget warning for one category after an entry (None when all is fine)."""
    u = next((x for x in month_summary(snap, month)["usage"]
              if x["cat"] == cat and x["type"] == "Expense"), None)
    if not u:
        return None
    if u["pct"] > 1:
        return f"{cat} is over budget: {u['actual']:,.0f} of {u['budget']:,.0f} ({u['pct'] * 100:.0f}%)."
    if u["pct"] > 0.85:
        return f"{cat} is at {u['pct'] * 100:.0f}% of its budget."
    return None


def trend(snap, month, n=6):
    months = [add_months(month, -i) for i in range(n - 1, -1, -1)]
    inc = {m: 0.0 for m in months}
    exp = {m: 0.0 for m in months}
    for t in snap["txs"]:
        m = t["date"][:7]
        if m in inc:
            if t["type"] == "Income":
                inc[m] += t["amount"]
            elif t["type"] == "Expense":
                exp[m] -= t["amount"]
    return months, [inc[m] for m in months], [exp[m] for m in months]


def daily_cumulative(snap, month):
    y, m = int(month[:4]), int(month[5:7])
    days = month_days(y, m)
    per = [0.0] * (days + 1)
    for t in month_txs(snap, month):
        if t["type"] == "Expense":
            try:
                per[int(t["date"][8:10])] -= t["amount"]
            except (ValueError, IndexError):
                pass
    cum, run = [], 0.0
    for d in range(1, days + 1):
        run += per[d]
        cum.append(run)
    return cum


# -- suggestions -------------------------------------------------------------------------
def history(snap, limit=600):
    """Frequency tables used to rank buttons: categories, sub-categories, descriptions, amounts."""
    txs = snap["txs"][-limit:]
    cats, subs = Counter(), Counter()
    descs, amts = defaultdict(Counter), defaultdict(Counter)
    last_amt = {}
    for t in txs:
        cats[t["cat"]] += 1
        subs[(t["cat"], t["sub"])] += 1
        if t["desc"].strip():
            descs[(t["cat"], t["sub"])][t["desc"].strip()] += 1
        amts[(t["cat"], t["sub"], t["desc"].strip())][abs(t["amount"])] += 1
        last_amt[(t["cat"], t["sub"], t["desc"].strip())] = abs(t["amount"])
    return {"cats": cats, "subs": subs, "descs": descs, "amts": amts, "last_amt": last_amt}


def top_descs(hist, cat, sub, n=6):
    return [d for d, _ in hist["descs"].get((cat, sub), Counter()).most_common(n)]


def top_amounts(hist, cat, sub, desc, n=3):
    key = (cat, sub, desc.strip())
    out = []
    last = hist["last_amt"].get(key)
    if last is not None:
        out.append(last)
    for a, _ in hist["amts"].get(key, Counter()).most_common(n):
        if a not in out:
            out.append(a)
    return out[:n]


def recent_combos(snap, n=6):
    """Most recent distinct (type, category, sub, description, amount) combinations."""
    seen, out = set(), []
    for t in reversed(snap["txs"]):
        if t["type"] not in ("Income", "Expense"):
            continue
        key = (t["cat"], t["sub"], t["desc"].strip(), abs(t["amount"]))
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": t["type"], "cat": t["cat"], "sub": t["sub"], "desc": t["desc"].strip(),
                    "amount": abs(t["amount"])})
        if len(out) >= n:
            break
    return out


def recent_entries(snap, n=8):
    txs = sorted(snap["txs"], key=lambda t: (t["date"], t["row"]))
    return list(reversed(txs[-n:]))


def history_page(snap, page=0, size=10):
    """One page of the transaction history, newest first. Returns (entries, total, page, pages);
    `page` is clamped, so a page that no longer exists (after a delete) falls back to the last one."""
    txs = sorted(snap["txs"], key=lambda t: (t["date"], t["row"]), reverse=True)
    pages = max(1, -(-len(txs) // size))
    page = min(max(page, 0), pages - 1)
    return txs[page * size:(page + 1) * size], len(txs), page, pages


def search(snap, text, n=10):
    q = text.strip().lower()
    hits = [t for t in snap["txs"] if q in f"{t['cat']} {t['sub']} {t['desc']}".lower()]
    hits.sort(key=lambda t: (t["date"], t["row"]), reverse=True)
    return hits[:n], len(hits)


def find(snap, q, month=None, sort="new"):
    """All entries where every word of `q` matches the category, sub-category, description or date
    (a number also matches an amount). `month` ('1405-07') limits the date. Sorted new/old/big."""
    words = [norm(w).lower() for w in q.split()]
    amounts = [parse_amount(w) for w in words]
    hits = []
    for t in snap["txs"]:
        if month and not t["date"].startswith(month):
            continue
        hay = norm(f"{t['cat']} {t['sub']} {t['desc']} {t['date']}").lower()
        if all(w in hay or (a is not None and abs(abs(t["amount"]) - a) < 0.005)
               for w, a in zip(words, amounts)):
            hits.append(t)
    if sort == "big":
        hits.sort(key=lambda t: (abs(t["amount"]), t["date"], t["row"]), reverse=True)
    else:
        hits.sort(key=lambda t: (t["date"], t["row"]), reverse=(sort != "old"))
    return hits


def sum_up(hits):
    """Totals for a list of entries: income, expenses, net, average, largest, by month and category."""
    income = sum(t["amount"] for t in hits if t["amount"] > 0)
    expense = -sum(t["amount"] for t in hits if t["amount"] < 0)
    by_month, by_cat = defaultdict(float), defaultdict(float)
    for t in hits:
        by_month[t["date"][:7]] += t["amount"]
        by_cat[t["cat"]] += t["amount"]
    largest = max(hits, key=lambda t: abs(t["amount"]), default=None)
    return {"count": len(hits), "income": income, "expense": expense,
            "net": sum(t["amount"] for t in hits),
            "average": (sum(abs(t["amount"]) for t in hits) / len(hits)) if hits else 0.0,
            "largest": largest,
            "by_month": sorted(by_month.items()),
            "by_cat": sorted(by_cat.items(), key=lambda kv: abs(kv[1]), reverse=True)}


def debt_view(d, today=None):
    paid = d["original"] - d["current"]
    pct = paid / d["original"] if d["original"] else 0.0
    months = None
    if d["current"] > 0 and d["minpay"] > 0:
        months = int(-(-d["current"] // d["minpay"]))
    return {"pct": pct, "months": months}


def goal_pct(g):
    return g["current"] / g["target"] if g["target"] else 0.0
