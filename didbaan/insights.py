"""Weekly and monthly coaching messages.

Privacy: all numbers are worked out here, in plain Python, from the sheet snapshot. Only aggregates
are ever sent to Gemini: category totals and percentages, with goals and debts replaced by aliases
(G1, D1, ...). No descriptions, no merchants, no exact dates. Gemini only turns those numbers into
short, friendly advice. When it is off, out of quota or fails, a rule-based message built from the
same facts is sent instead, so the feature never depends on the API.
"""
import html
import json
import re
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import mean, median, pstdev

import jdatetime

from didbaan import reports
from didbaan.util import add_months, fmt, month_days

SYSTEM = """You are a sharp, kind money coach inside a private Telegram budget bot used by one household.
You receive a JSON object about their money: aggregated numbers, "findings" mined from their individual entries, and "levers" (ready-made ways to save, with amounts).

Your value is noticing what the person cannot see at a glance. They already see their own totals, charts and budgets, so NEVER recite totals, balances or category sums back to them. A number appears in your answer only as evidence for an insight.

How to write:
- Give {insight_count} insights. Each one: what you noticed (the behaviour or pattern, with its evidence), why it matters, and one specific next step with an amount.
- Look for: spending habits and leaks; timing problems (spending jumps after a large income, a big purchase leaving the account short and then borrowing); the same small purchase repeated many times that could be batched; vague entries that hide where money goes; entries recorded under the wrong type (loans logged as income or expenses); how consistently money is saved; and the gap between what the goals need each month and what is saved.
- If the data shows something going well, say so in one short line. Be specific, name the categories and labels involved, and stay kind: never scolding.
- No investment, product, tax or legal advice. If the data is thin, say so briefly instead of guessing.

Rules:
- Use ONLY figures that appear in the JSON. Never add several amounts together yourself; findings and levers already hold the sums you may quote.
- Refer to goals and debts only by their aliases (G1, D1, ...), exactly as written.
- Write in {language}. Telegram HTML only: <b> and <i> are the only allowed tags. No markdown. Use a plain dash for list items.
- "large_one_off_payments" (rent, a big purchase) are left out of the weekly habit numbers on purpose; mention them at most in passing.
- At most {words} words, then stop.
- {detail_note}"""

DETAIL_NOTES = {
    "totals": "You only have totals, so when a pattern would need more detail, say so and suggest logging fuller descriptions.",
    "patterns": "You see recurring item labels and ready-made findings, but not one-off descriptions. If a finding points at something you cannot see, describe it in general terms.",
    "full": "You also receive the entries themselves under 'transactions' (columns: date, type, category/sub-category, description, amount). Use them to understand what entries mean and spot patterns. Quote a single amount exactly as listed, but never sum amounts yourself.",
}
LIMITS = {"week": (3, 190), "month": (4, 250), "all": (5, 360)}


# -- helpers -------------------------------------------------------------------------------
def _r(x):
    return int(round(x))


def _pct(x):
    return int(round(x * 100))


def _txs_between(txs, start, end):
    """Entries with start <= date <= end (Jalali 'YYYY-MM-DD' strings compare correctly)."""
    return [t for t in txs if start <= t["date"] <= end]


def _spend_by_cat(txs):
    out = defaultdict(float)
    for t in txs:
        if t["type"] == "Expense":
            out[t["cat"]] -= t["amount"]
    return out


def alias_names(snap):
    names = {}
    for i, g in enumerate(snap.get("goals", []), 1):
        names[f"G{i}"] = g["name"]
    for i, d in enumerate(snap.get("debts", []), 1):
        names[f"D{i}"] = d["name"]
    return names


def _parse_deadline(text):
    m = re.match(r"\s*(\d{4})[-/](\d{1,2})[-/](\d{1,2})", str(text or ""))
    if not m:
        return None
    y, mo, d = int(m[1]), int(m[2]), int(m[3])
    try:
        if y > 1700:                                 # a Gregorian date: convert to Jalali
            j = jdatetime.date.fromgregorian(year=y, month=mo, day=d)
            return j.year, j.month
    except ValueError:
        return None
    return y, mo


def _goals_debts(snap, cur_month, saved_avg):
    goals, debts = [], []
    need_total = 0.0
    for i, g in enumerate(snap.get("goals", []), 1):
        remaining = max(0.0, g["target"] - g["current"])
        item = {"alias": f"G{i}", "progress_pct": _pct(g["current"] / g["target"]) if g["target"] else 0,
                "remaining": _r(remaining)}
        dl = _parse_deadline(g.get("date"))
        if dl and remaining > 0:
            left = (dl[0] * 12 + dl[1]) - (int(cur_month[:4]) * 12 + int(cur_month[5:7]))
            item["months_left"] = max(0, left)
            item["needed_per_month"] = _r(remaining / max(1, left))
            need_total += remaining / max(1, left)
        goals.append(item)
    for i, d in enumerate(snap.get("debts", []), 1):
        v = reports.debt_view(d)
        debts.append({"alias": f"D{i}", "paid_pct": _pct(v["pct"]), "remaining": _r(d["current"]),
                      "min_payment": _r(d["minpay"]), "months_left_at_min_payment": v["months"],
                      "rate_as_entered": d["rate"]})
    return goals, debts, need_total


def _recurring(txs, months, month_expense):
    """Small charges that repeat every month with a similar amount (subscriptions and the like):
    (count, monthly total). Needs 1-2 entries a month in at least 3 months, and each charge must be
    under 10% of the month's spending, so rent or daily coffee never count."""
    groups = defaultdict(lambda: defaultdict(list))
    for t in txs:
        if t["type"] == "Expense" and t["date"][:7] in months:
            groups[(t["sub"].lower(), t["desc"].strip().lower())][t["date"][:7]].append(-t["amount"])
    count, total = 0, 0.0
    for per_month in groups.values():
        if len(per_month) >= 3 and all(len(v) <= 2 for v in per_month.values()):
            vals = [sum(v) for v in per_month.values()]
            med = median(vals)
            if 0 < med <= 0.10 * month_expense and all(abs(v - med) <= 0.2 * med for v in vals):
                count += 1
                total += med
    return count, total


# -- facts ---------------------------------------------------------------------------------
def month_pace(snap, today):
    """Budget pace for the month in progress."""
    sts = reports.safe_to_spend(snap, today)
    days = month_days(today.year, today.month)
    elapsed = today.day / days
    over, near = [], []
    for u in reports.month_summary(snap, f"{today.year:04d}-{today.month:02d}")["usage"]:
        if u["type"] != "Expense":
            continue
        row = {"category": u["cat"], "used_pct": _pct(u["pct"]), "budget": _r(u["budget"]),
               "spent": _r(u["actual"])}
        if u["pct"] > 1:
            over.append(row)
        elif u["pct"] > 0.85 or u["pct"] > elapsed + 0.2:
            near.append(row)
    return {"day": today.day, "days_in_month": days, "elapsed_pct": _pct(elapsed),
            "budget_total": _r(sts["cap"]), "spent": _r(sts["spent"]), "used_pct": _pct(sts["pct"]),
            "left": _r(sts["left"]), "days_left": sts["days_left"], "per_day_left": _r(sts["per_day"]),
            "pace_ahead_pct": (_pct(sts["pct"]) - _pct(elapsed)) if today.day >= 7 else None,
            "projected_month_spend": _r(sts["spent"] / elapsed) if today.day >= 10 and elapsed else None,
            "over_budget": over[:4], "near_budget": near[:4]}


def weekly_facts(snap, today):
    start = fmt(today - timedelta(days=6))
    prev_start, prev_end = fmt(today - timedelta(days=13)), fmt(today - timedelta(days=7))
    cur_month = f"{today.year:04d}-{today.month:02d}"
    avg_month_exp = sum(reports.month_summary(snap, add_months(cur_month, -i))["expense"] for i in (1, 2, 3)) / 3
    big = 0.20 * avg_month_exp if avg_month_exp else float("inf")      # one payment this large is not a habit
    is_big = lambda t: t["type"] == "Expense" and -t["amount"] >= big
    week_all = _txs_between(snap["txs"], start, fmt(today))
    week = [t for t in week_all if not is_big(t)]
    prev = [t for t in _txs_between(snap["txs"], prev_start, prev_end) if not is_big(t)]
    large = [t for t in week_all if is_big(t)]
    cats, prev_cats = _spend_by_cat(week), _spend_by_cat(prev)
    spent, prev_spent = sum(cats.values()), sum(prev_cats.values())
    per_day = defaultdict(float)
    for t in week:
        if t["type"] == "Expense":
            per_day[t["date"]] -= t["amount"]
    days = {fmt(today - timedelta(days=i)) for i in range(7)}
    top = sorted(cats.items(), key=lambda kv: kv[1], reverse=True)[:4]
    month = month_pace(snap, today)
    saved_avg = _saved_avg(snap, cur_month, 3)
    goals, debts, need_total = _goals_debts(snap, cur_month, saved_avg)
    facts = {
        "period": "last 7 days",
        "spent": _r(spent), "previous_7_days_spent": _r(prev_spent),
        "change_pct": _pct((spent - prev_spent) / prev_spent) if prev_spent else None,
        "income": _r(sum(t["amount"] for t in week if t["type"] == "Income")),
        "entries": len(week_all),
        "large_one_off_payments": {"count": len(large), "total": _r(sum(-t["amount"] for t in large)),
                                   "note": "excluded from spent, categories and comparisons above"},
        "top_categories": [{"category": c, "amount": _r(a), "share_pct": _pct(a / spent) if spent else 0,
                            "previous_7_days": _r(prev_cats.get(c, 0.0))} for c, a in top],
        "no_spend_days": sum(1 for d in days if per_day.get(d, 0.0) <= 0),
        "biggest_day_share_pct": _pct(max(per_day.values()) / spent) if spent and per_day else 0,
        "month_so_far": month,
        "goals": goals, "debts": debts,
        "avg_saved_per_month_last_3": _r(saved_avg), "goals_need_per_month": _r(need_total),
    }
    facts["levers"] = _weekly_levers(facts)
    return facts


def _saved_avg(snap, month, n):
    """Average per month put into Savings over the n full months before `month`."""
    vals = [reports.month_summary(snap, add_months(month, -i))["savings"] for i in range(1, n + 1)]
    return sum(vals) / n


def monthly_facts(snap, today):
    cur = f"{today.year:04d}-{today.month:02d}"
    month = add_months(cur, -1)                      # the month that just ended
    base = [add_months(month, -i) for i in range(1, 4)]
    s = reports.month_summary(snap, month)
    bs = [reports.month_summary(snap, m) for m in base]
    types = reports.cat_types(snap)
    exp_now = {c: v for c, v in s["spent"].items() if types.get(c) == "Expense"}
    avg_cat = defaultdict(float)
    for b in bs:
        for c, v in b["spent"].items():
            if types.get(c) == "Expense":
                avg_cat[c] += v / 3
    avg_exp = sum(b["expense"] for b in bs) / 3
    avg_inc = sum(b["income"] for b in bs) / 3
    has_base = any(b["count"] for b in bs)
    rise = sorted(((c, v - avg_cat.get(c, 0.0)) for c, v in exp_now.items()), key=lambda kv: kv[1], reverse=True)
    rise = [(c, d) for c, d in rise if d > 0 and d > 0.03 * max(s["expense"], 1)][:3]
    top = sorted(exp_now.items(), key=lambda kv: kv[1], reverse=True)[:4]
    rec_n, rec_total = _recurring(snap["txs"], {month, *base[:2]}, s["expense"])
    saved_avg = sum(b["savings"] for b in bs) / 3
    goals, debts, need_total = _goals_debts(snap, cur, saved_avg)
    inc = s["income"]
    facts = {
        "period": f"month {month}", "entries": s["count"],
        "income": _r(inc), "expenses": _r(s["expense"]), "debt_payments": _r(s["debt"]),
        "saved": _r(s["savings"]), "left_over": _r(s["net"]),
        "saving_rate_pct": _pct(s["savings"] / inc) if inc else None,
        "vs_previous_3_months_avg": None if not has_base else {
            "expenses_change_pct": _pct((s["expense"] - avg_exp) / avg_exp) if avg_exp else None,
            "income_change_pct": _pct((inc - avg_inc) / avg_inc) if avg_inc else None,
            "avg_saved": _r(saved_avg)},
        "top_categories": [{"category": c, "amount": _r(a),
                            "share_pct": _pct(a / s["expense"]) if s["expense"] else 0} for c, a in top],
        "biggest_increases_vs_avg": [{"category": c, "extra": _r(d), "avg": _r(avg_cat.get(c, 0.0))} for c, d in rise],
        "budget": {"over": [{"category": u["cat"], "used_pct": _pct(u["pct"]), "over_by": _r(u["actual"] - u["budget"])}
                            for u in s["usage"] if u["type"] == "Expense" and u["pct"] > 1][:4],
                   "within": sum(1 for u in s["usage"] if u["type"] == "Expense" and u["pct"] <= 1),
                   "tracked": sum(1 for u in s["usage"] if u["type"] == "Expense")},
        "small_recurring_charges": {"count": rec_n, "monthly_total": _r(rec_total),
                              "share_of_expenses_pct": _pct(rec_total / s["expense"]) if s["expense"] else 0},
        "goals": goals, "debts": debts,
        "avg_saved_per_month_last_3": _r(saved_avg), "goals_need_per_month": _r(need_total),
    }
    facts["levers"] = _monthly_levers(facts, rise, s, avg_cat)
    return facts


# -- levers: the concrete, pre-computed ways to improve ------------------------------------
def _weekly_levers(f):
    out = []
    m = f["month_so_far"]
    for row in m["over_budget"][:2]:
        out.append({"action": f"{row['category']} is already over its monthly budget: pause it for the rest of the month",
                    "effect": "stops the overspend growing"})
    if m["budget_total"] and m["projected_month_spend"] and m["projected_month_spend"] > m["budget_total"]:
        out.append({"action": "keep daily spending to the per-day allowance for the rest of the month",
                    "per_day_allowance": m["per_day_left"],
                    "projected_overspend": m["projected_month_spend"] - m["budget_total"]})
    for c in f["top_categories"][:2]:
        if c["previous_7_days"] and c["amount"] > 1.25 * c["previous_7_days"]:
            out.append({"action": f"bring {c['category']} back to last week's level",
                        "saves_this_week": c["amount"] - c["previous_7_days"]})
    return out[:4]


def _monthly_levers(f, rise, s, avg_cat):
    out = []
    for c, d in rise[:2]:
        out.append({"action": f"bring {c} back to its 3-month average", "saves_per_month": _r(d)})
    if f["top_categories"]:
        c = f["top_categories"][0]
        out.append({"action": f"trim {c['category']} by 10%", "saves_per_month": _r(c["amount"] * 0.10)})
    for b in f["budget"]["over"][:2]:
        out.append({"action": f"keep {b['category']} inside its budget", "saves_per_month": b["over_by"]})
    gap = f["goals_need_per_month"] - f["avg_saved_per_month_last_3"]
    if gap > 0:
        out.append({"action": "close the goals gap: goals need more per month than is being saved",
                    "gap_per_month": _r(gap)})
    return out[:5]


# -- deep analysis: patterns found in the individual entries (all computed locally) ---------------
VAGUE = {"", "mystery", "misc", "miscellaneous", "other", "others", "unknown", "stuff", "things", "random",
         "something", "various", "untracked", "unassigned", "?", "??", "???"}
LOANISH = re.compile(r"\b(lend|lent|loan|loans|borrow\w*|owe[sd]?|repay\w*|pay ?back|paid back|debt)\b", re.I)
SPLIT_ITEMS = re.compile(r"\s*(?:,|\+|&|/)\s*")


def _label(desc):
    return re.sub(r"\s+", " ", str(desc).strip().lower())[:40]


def _items(desc):
    """'Water, Cookies, Cigarettes' -> ['water', 'cookies', 'cigarettes']."""
    out = []
    for part in SPLIT_ITEMS.split(str(desc).lower()):
        p = re.sub(r"[^\w\s\-.']", "", part).strip()
        if len(p) >= 3 and not p.replace(" ", "").isdigit():
            out.append(p[:40])
    return out


def _month_rows(txs, exclude=None):
    rows = defaultdict(lambda: defaultdict(float))
    for t in txs:
        r, a = rows[t["date"][:7]], t["amount"]
        r["net"] += a
        if t["type"] == "Income":
            r["income"] += a
        elif t["type"] == "Expense":
            r["expense"] -= a
        elif t["type"] == "Debt":
            r["debt_in" if a > 0 else "debt_out"] += abs(a)
        elif t["type"] == "Savings":
            r["saved"] -= a
    keys = ("income", "expense", "debt_in", "debt_out", "saved", "net")
    return [{"month": m, **{k: rows[m][k] for k in keys}} for m in sorted(rows) if m != exclude]


def findings(snap, today, kind):
    """Patterns in the entries, as small aggregate facts. Returns (findings, levers). Only labels that
    repeat (3+ entries) are ever included, never one-off descriptions, so this is safe to send in
    'patterns' mode."""
    cur = f"{today.year:04d}-{today.month:02d}"
    txs = snap["txs"] if kind == "all" else [t for t in snap["txs"] if t["date"][:7] >= add_months(cur, -3)]
    table = _month_rows(txs, exclude=cur)                       # complete months only
    exp_months = [r["expense"] for r in table if r["expense"] > 0]
    avg_exp = sum(exp_months) / len(exp_months) if exp_months else 0.0
    exp_txs = [t for t in txs if t["type"] == "Expense"]
    total_exp = sum(-t["amount"] for t in exp_txs)
    out = {"window": "all history" if kind == "all" else "last 3 full months and this one",
           "complete_months": len(table)}
    levers = []

    # items that keep coming back (split multi-item descriptions)
    items = defaultdict(lambda: {"count": 0, "total": 0.0, "months": set()})
    for t in exp_txs:
        for it in set(_items(t["desc"])):
            d = items[it]
            d["count"] += 1
            d["total"] += -t["amount"]
            d["months"].add(t["date"][:7])
    rec = sorted(((k, v) for k, v in items.items() if v["count"] >= 3 and k not in VAGUE),
                 key=lambda kv: kv[1]["total"], reverse=True)[:12]
    if rec:
        out["recurring_items"] = {
            "note": "an item can sit inside multi-item entries, so entries_total is an upper bound",
            "top": [{"label": k, "entries": v["count"], "entries_total": _r(v["total"]),
                     "avg_per_entry": _r(v["total"] / v["count"]), "months_seen": len(v["months"])} for k, v in rec]}

    # vague or empty descriptions hide where money goes
    vague = [t for t in exp_txs if _label(t["desc"]) in VAGUE]
    if vague:
        vt = sum(-t["amount"] for t in vague)
        labs = Counter(_label(t["desc"]) or "(no description)" for t in vague)
        out["vague_entries"] = {"count": len(vague), "total": _r(vt),
                                "share_of_expenses_pct": _pct(vt / total_exp) if total_exp else 0,
                                "labels": [l for l, n in labs.most_common(3) if n >= 3 or l == "(no description)"]}
        levers.append({"action": "give vague entries a real description, or one capped 'unassigned' category",
                       "entries": len(vague), "total": _r(vt)})
    by_label = defaultdict(list)
    for t in exp_txs:
        lab = _label(t["desc"])
        if lab not in VAGUE:
            by_label[lab].append(-t["amount"])
    opaque = [{"label": lab, "entries": len(a), "total": _r(sum(a)), "smallest": _r(min(a)), "largest": _r(max(a))}
              for lab, a in by_label.items()
              if len(a) >= 5 and mean(a) > 0 and pstdev(a) / mean(a) > 0.6 and sum(a) >= 0.03 * total_exp]
    if opaque:
        out["same_label_wildly_different_amounts"] = sorted(opaque, key=lambda r: r["total"], reverse=True)[:3]

    # many small purchases in one place: candidates for batching
    if avg_exp:
        groups = defaultdict(list)
        for t in exp_txs:
            groups[(t["cat"], t["sub"])].append(t)
        small = []
        for (c, sub), g in groups.items():
            amts = [-t["amount"] for t in g]
            if len(g) >= 15 and median(amts) <= 0.015 * avg_exp and sum(amts) >= 0.01 * total_exp:
                months = {t["date"][:7] for t in g}
                labs = Counter(_label(t["desc"]) for t in g)
                small.append({"category": c, "sub_category": sub, "entries": len(g), "total": _r(sum(amts)),
                              "median_entry": _r(median(amts)), "entries_per_month": round(len(g) / len(months), 1),
                              "top_labels": [{"label": l, "entries": n} for l, n in labs.most_common(4)
                                             if n >= 3 and l not in VAGUE]})
        if small:
            out["frequent_small_purchases"] = sorted(small, key=lambda r: r["total"], reverse=True)[:4]
            top = out["frequent_small_purchases"][0]
            levers.append({"action": f"batch the many small {top['sub_category']} purchases into fewer, larger ones",
                           "entries_per_month_now": top["entries_per_month"], "total_in_window": top["total"]})

    # loans recorded as income or expenses
    mis = [t for t in txs if t["type"] in ("Income", "Expense") and LOANISH.search(str(t["desc"]))]
    if mis:
        out["loans_recorded_as_income_or_expense"] = {
            "count": len(mis), "money_out": _r(sum(-t["amount"] for t in mis if t["amount"] < 0)),
            "money_in": _r(sum(t["amount"] for t in mis if t["amount"] > 0)),
            "categories": sorted({f"{t['cat']}/{t['sub']}" for t in mis})[:4]}
        levers.append({"action": "record loans given or received as Debt, not income or expenses, so your ratios stay true",
                       "entries": len(mis)})

    # borrowing
    borrowed = sum(t["amount"] for t in txs if t["type"] == "Debt" and t["amount"] > 0)
    repaid = -sum(t["amount"] for t in txs if t["type"] == "Debt" and t["amount"] < 0)
    if borrowed:
        out["borrowing"] = {"borrowed": _r(borrowed), "repaid": _r(repaid),
                            "borrow_entries": sum(1 for t in txs if t["type"] == "Debt" and t["amount"] > 0)}

    # income spikes: what happened to the money
    incomes = [r["income"] for r in table if r["income"] > 0]
    if len(incomes) >= 3:
        usual = median(incomes)
        spikes = []
        for i, r in enumerate(table):
            if r["income"] >= 1.5 * usual:
                prev = table[i - 1] if i else None
                spikes.append({"month": r["month"], "income_vs_usual_x": round(r["income"] / usual, 1),
                               "expenses_vs_previous_month_x": round(r["expense"] / prev["expense"], 1)
                               if prev and prev["expense"] else None,
                               "saved_pct_of_income": _pct(r["saved"] / r["income"]), "extra_income": _r(r["income"] - usual)})
        if spikes:
            out["income_spikes"] = spikes[-3:]
            last = spikes[-1]
            if last["saved_pct_of_income"] < 25:
                levers.append({"action": "set aside 25% of any unusually large income the day it arrives",
                               "example_for_" + last["month"]: _r(0.25 * last["extra_income"])})

    # months that ended below zero, and whether borrowing followed
    crunch = []
    for i, r in enumerate(table):
        if r["net"] < 0:
            nxt = table[i + 1] if i + 1 < len(table) else None
            crunch.append({"month": r["month"], "ended_at": _r(r["net"]), "saved_that_month": _r(r["saved"]),
                           "borrowed_that_or_next_month": _r(r["debt_in"] + (nxt["debt_in"] if nxt else 0))})
    if crunch:
        out["months_ending_below_zero"] = crunch[-3:]
        if avg_exp:
            levers.append({"action": "keep one month of living expenses as an untouched cash floor before saving more",
                           "floor": _r(avg_exp)})

    # savings consistency
    if len(table) >= 2:
        saved = [max(0.0, r["saved"]) for r in table]
        if sum(saved):
            out["savings_pattern"] = {"months_with_no_saving": sum(1 for x in saved if x == 0), "of_months": len(table),
                                      "largest_month_share_pct": _pct(max(saved) / sum(saved))}
        else:
            out["savings_pattern"] = {"months_with_no_saving": len(table), "of_months": len(table)}

    # a few big entries versus the rest
    if avg_exp and exp_txs:
        seen = Counter((t["cat"], t["sub"], _label(t["desc"])) for t in exp_txs)
        bigs = [t for t in exp_txs if -t["amount"] >= 0.10 * avg_exp
                and seen[(t["cat"], t["sub"], _label(t["desc"]))] < 3]          # rent and other fixed bills are not "purchases"
        big = sorted(bigs, key=lambda t: t["amount"])[:5]
        if big:
            out["big_single_purchases"] = {
                "count_over_10pct_of_a_typical_month": len(bigs),
                "share_of_expenses_pct": _pct(sum(-t["amount"] for t in bigs) / total_exp),
                "largest": [{"category": t["cat"], "sub_category": t["sub"], "amount": _r(-t["amount"]),
                             "month": t["date"][:7]} for t in big]}
    return out, levers


def all_facts(snap, today):
    cur = f"{today.year:04d}-{today.month:02d}"
    table = _month_rows(snap["txs"], exclude=cur)
    saved_avg = _saved_avg(snap, cur, 3)
    goals, debts, need_total = _goals_debts(snap, cur, saved_avg)
    return {
        "period": "all history, current month excluded", "entries": len(snap["txs"]), "complete_months": len(table),
        "monthly": [{"month": r["month"], "income": _r(r["income"]), "expenses": _r(r["expense"]),
                     "borrowed": _r(r["debt_in"]), "debt_repaid": _r(r["debt_out"]), "saved": _r(r["saved"]),
                     "left_over": _r(r["net"])} for r in table[-12:]],
        "goals": goals, "debts": debts,
        "avg_saved_per_month_last_3": _r(saved_avg), "goals_need_per_month": _r(need_total), "levers": []}


def build_facts(snap, today, kind):
    """Everything computed locally for a review: the period's facts plus findings and their levers."""
    f = {"week": weekly_facts, "month": monthly_facts, "all": all_facts}[kind](snap, today)
    found, lv = findings(snap, today, kind)
    f["findings"] = found
    f["levers"] = f.get("levers", []) + [dict(l, from_findings=True) for l in lv]
    return f


def remote_view(facts, detail):
    """What is allowed to leave the bot at each privacy level ('totals' sends no findings at all)."""
    out = dict(facts)
    levers = facts.get("levers", [])
    if detail == "totals":
        out.pop("findings", None)
        levers = [l for l in levers if not l.get("from_findings")]
    out["levers"] = [{k: v for k, v in l.items() if k != "from_findings"} for l in levers]
    return out


def ledger(snap, today, kind, cap=1200):
    """The entries of the period, for 'full' mode only."""
    cur = f"{today.year:04d}-{today.month:02d}"
    if kind == "week":
        rows = _txs_between(snap["txs"], fmt(today - timedelta(days=6)), fmt(today))
    elif kind == "month":
        rows = [t for t in snap["txs"] if t["date"].startswith(add_months(cur, -1))]
    else:
        rows = list(snap["txs"])
    rows = sorted(rows, key=lambda t: (t["date"], t["row"]))[-cap:]
    return {"columns": ["date", "type", "category/sub-category", "description", "amount"],
            "rows": [[t["date"], t["type"], f"{t['cat']}/{t['sub']}", str(t["desc"])[:60], _r(t["amount"])] for t in rows]}



# -- rule-based fallback -------------------------------------------------------------------
def _m(x):
    return f"{int(x):,}"


def _finding_lines(fd):
    """Plain-language lines for the findings (used when Gemini is not available)."""
    e = lambda x: html.escape(str(x), quote=False)
    out = []
    v = fd.get("vague_entries")
    if v:
        out.append(f"{v['count']} entries ({v['share_of_expenses_pct']}% of spending, {_m(v['total'])}) have vague or no "
                   "descriptions, so it is unclear where that money goes. Name them or give them a capped category.")
    for r in fd.get("same_label_wildly_different_amounts", [])[:1]:
        out.append(f"\"{e(r['label'])}\" was logged {r['entries']} times with amounts from {_m(r['smallest'])} to "
                   f"{_m(r['largest'])}. That label hides what the money is really for.")
    for g in fd.get("frequent_small_purchases", [])[:2]:
        lab = f" (mostly {e(g['top_labels'][0]['label'])})" if g["top_labels"] else ""
        out.append(f"{g['entries']} small {e(g['sub_category'])} purchases{lab}, about {g['entries_per_month']} a month, "
                   f"{_m(g['total'])} in total. Fewer, larger purchases usually cost less.")
    mis = fd.get("loans_recorded_as_income_or_expense")
    if mis:
        out.append(f"{mis['count']} entries mention loans but are recorded as income or expenses. Record them as Debt so "
                   "your income and spending ratios stay true.")
    for sp in fd.get("income_spikes", [])[-1:]:
        x = sp["expenses_vs_previous_month_x"]
        out.append(f"In {sp['month']} income was {sp['income_vs_usual_x']}x the usual"
                   + (f" and spending rose {x}x on the month before" if x and x > 1.3 else "")
                   + f"; {sp['saved_pct_of_income']}% of it was saved.")
    for c in fd.get("months_ending_below_zero", [])[-1:]:
        out.append(f"{c['month']} ended {_m(abs(c['ended_at']))} below zero"
                   + (f" and {_m(c['borrowed_that_or_next_month'])} was borrowed around then." if c["borrowed_that_or_next_month"] else "."))
    sv = fd.get("savings_pattern")
    if sv and sv["months_with_no_saving"]:
        out.append(f"Nothing was saved in {sv['months_with_no_saving']} of {sv['of_months']} full months.")
    bg = fd.get("big_single_purchases")
    if bg and bg["share_of_expenses_pct"] >= 30:
        out.append(f"{bg['count_over_10pct_of_a_typical_month']} big purchases make up {bg['share_of_expenses_pct']}% of spending.")
    ri = fd.get("recurring_items", {}).get("top", [])[:3]
    if ri:
        out.append("Items that keep coming back: " + ", ".join(f"{e(r['label'])} ({r['entries']}x)" for r in ri) + ".")
    return out


def fallback_text(kind, f, names):
    e = lambda x: html.escape(str(x), quote=False)
    nm = lambda alias: e(names.get(alias, alias))
    lines = _finding_lines(f.get("findings", {}))[:5]
    if len(lines) < 2:                                    # little to say about patterns: add the period's numbers
        if kind == "week":
            if f["change_pct"] is not None:
                way = "up" if f["change_pct"] > 0 else "down"
                lines.append(f"Spending was {way} {abs(f['change_pct'])}% on the week before.")
            m = f["month_so_far"]
            for r in m["over_budget"]:
                lines.append(f"{e(r['category'])} is over budget ({r['used_pct']}%).")
            if m["budget_total"] and m["projected_month_spend"] and m["projected_month_spend"] > m["budget_total"]:
                lines.append(f"At this pace the month ends near {_m(m['projected_month_spend'])} against a budget of "
                             f"{_m(m['budget_total'])}. About <b>{_m(m['per_day_left'])}</b> a day keeps you on track.")
        elif kind == "month":
            v = f["vs_previous_3_months_avg"]
            if v and v["expenses_change_pct"] is not None:
                way = "more" if v["expenses_change_pct"] > 0 else "less"
                lines.append(f"Spending was {abs(v['expenses_change_pct'])}% {way} than your 3-month average.")
            for r in f["biggest_increases_vs_avg"][:2]:
                lines.append(f"{e(r['category'])} ran {_m(r['extra'])} above its usual level.")
            rc = f["small_recurring_charges"]
            if rc["count"]:
                lines.append(f"{rc['count']} small recurring charges (subscriptions and the like) add up to "
                             f"{_m(rc['monthly_total'])} a month. Worth a quick review.")
        else:
            lines.append("Not enough history yet for patterns. A few more complete months will help.")
    for g in f["goals"]:
        if "needed_per_month" in g:
            lines.append(f"{nm(g['alias'])} is {g['progress_pct']}% done and needs about {_m(g['needed_per_month'])} a month.")
    if f["goals_need_per_month"] > f["avg_saved_per_month_last_3"]:
        lines.append(f"Your goals need {_m(f['goals_need_per_month'])} a month and you have been saving "
                     f"{_m(f['avg_saved_per_month_last_3'])}.")
    tries = 0
    for lv in f["levers"]:
        amount = (lv.get("saves_per_month") or lv.get("saves_this_week") or lv.get("per_day_allowance")
                  or lv.get("floor") or lv.get("total") or lv.get("total_in_window"))
        if amount and tries < 2:
            lines.append(f"Try: {e(lv['action'])} (about {_m(amount)}).")
            tries += 1
    return "\n".join("- " + ln for ln in lines)


# -- Gemini ----------------------------------------------------------------------------------
def prompt_payload(kind, facts):
    return json.dumps({"review": {"week": "weekly", "month": "monthly", "all": "all-time"}[kind], **facts},
                      ensure_ascii=False, separators=(",", ":"))


def clean(text, names):
    """Turns model output into safe Telegram HTML: only <b> and <i> survive; goal aliases get real names."""
    t = re.sub(r"^```\w*\n?|```$", "", text.strip())
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"<i>\1</i>", t, flags=re.S)
    t = html.escape(t, quote=False)
    for tag in ("b", "i"):
        t = t.replace(f"&lt;{tag}&gt;", f"<{tag}>").replace(f"&lt;/{tag}&gt;", f"</{tag}>")
    for tag in ("b", "i"):                           # never leave a tag unclosed
        if t.count(f"<{tag}>") != t.count(f"</{tag}>"):
            t = t.replace(f"<{tag}>", "").replace(f"</{tag}>", "")
    t = re.sub(r"\b([GD]\d{1,2})\b", lambda m: "<b>" + html.escape(names[m[1]]) + "</b>" if m[1] in names else m[0], t)
    return t[:3500]


async def generate(kind, facts, names, *, models, language="English", detail="totals", transport=None):
    """Asks Gemini for the message. Returns (clean HTML or None, reason). On None the caller falls back to the
    rule-based text and can say why (reason is one of the codes in ai.py: no_key, quota, error, blocked ...)."""
    from didbaan import ai
    count, words = LIMITS[kind]
    system = SYSTEM.format(language=language, insight_count=f"{count - 1} to {count}", words=words,
                           detail_note=DETAIL_NOTES[detail])
    text, reason = await ai.ask(system, prompt_payload(kind, facts), models=models, max_tokens=8000,
                                temperature=0.5, no_thinking=False, thinking_budget=1024, total_timeout=45, transport=transport)
    if text and len(text) > 40:
        return clean(text, names), ai.OK
    return None, (reason if reason != ai.OK else ai.BLOCKED)
