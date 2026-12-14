"""Spending forecasts and behaviour patterns, computed on the bot from the sheet snapshot (pure Python).

The numbers are worked out here, on purpose: a forecast has to be repeatable and checkable, and it costs no
API quota. The charts are drawn by the chart worker from the dict `build()` returns, and Gemini (optional)
only writes a short note about those numbers. Nothing in the result contains descriptions or names, apart
from category, goal and debt names the person already sees on screen.

Method, in plain words
  * month end: money spent so far this month is divided by the share of a month's spending that was usually
    already spent by this day (the median of the last few months). The range comes from the lowest and the
    highest share seen. Big one-off payments (rent, a purchase) are kept apart so they do not distort it.
  * next months: a recent-weighted average of the last 6 full months plus half of the trend, with a range
    from how much the months moved around.
  * categories: recent-weighted average of the last 4 full months per category against its budget.
  * goals and debts: remaining amount divided by what was actually put into each over the last 3 months.
"""
import math
from collections import defaultdict
from statistics import median, pstdev

import jdatetime

from didbaan import reports
from didbaan.util import add_months, month_days

MIN_MONTHS = 3


def _r(x):
    return int(round(x))


# -- small statistics ------------------------------------------------------------------------------------
def wmean(vals):
    """Average where newer values weigh more (weights 1, 2, 3 ... oldest to newest)."""
    if not vals:
        return 0.0
    w = range(1, len(vals) + 1)
    return sum(v * k for v, k in zip(vals, w)) / sum(w)


def slope(vals):
    """Least-squares change per step."""
    n = len(vals)
    if n < 3:
        return 0.0
    mx, my = (n - 1) / 2, sum(vals) / n
    den = sum((i - mx) ** 2 for i in range(n))
    return sum((i - mx) * (v - my) for i, v in enumerate(vals)) / den if den else 0.0


def project(vals, steps=3, damp=0.5):
    """(forecast list, band list) for the next `steps` values of a monthly series."""
    recent = vals[-6:]
    level = wmean(recent)
    tr = slope(recent) * damp
    spread = pstdev(recent) if len(recent) > 1 else 0.0
    spread = max(spread, 0.05 * level)
    fc = [max(0.0, level + tr * i) for i in range(1, steps + 1)]
    band = [spread * (1 + 0.25 * (i - 1)) for i in range(1, steps + 1)]
    return fc, band


# -- the monthly table -----------------------------------------------------------------------------------
def month_table(snap, cur, n=12):
    """Complete months before `cur` that hold any entry: income, expense, debt, saved and per-category spend."""
    rows = defaultdict(lambda: {"income": 0.0, "expense": 0.0, "debt": 0.0, "saved": 0.0, "cats": defaultdict(float)})
    for t in snap["txs"]:
        m = t["date"][:7]
        if m >= cur:
            continue
        r, a = rows[m], t["amount"]
        if t["type"] == "Income":
            r["income"] += a
        elif t["type"] == "Expense":
            r["expense"] -= a
            r["cats"][t["cat"]] -= a
        elif t["type"] == "Debt":
            r["debt"] -= a
        elif t["type"] == "Savings":
            r["saved"] -= a
    months = sorted(rows)[-n:]
    return [dict(month=m, **{k: v for k, v in rows[m].items()}) for m in months]


def big_threshold(table):
    exp = [r["expense"] for r in table[-6:] if r["expense"] > 0]
    return 0.20 * (sum(exp) / len(exp)) if exp else float("inf")


def _expenses_by_day(snap, month, big):
    """(habit per day, big per day) for one month, index 1..days."""
    y, m = int(month[:4]), int(month[5:7])
    days = month_days(y, m)
    habit, bigs = [0.0] * (days + 1), [0.0] * (days + 1)
    for t in snap["txs"]:
        if t["type"] != "Expense" or not t["date"].startswith(month):
            continue
        try:
            d = int(t["date"][8:10])
        except ValueError:
            continue
        if 1 <= d <= days:
            (bigs if -t["amount"] >= big else habit)[d] += -t["amount"]
    return habit, bigs


def _cum(per_day):
    out, run = [0.0], 0.0
    for v in per_day[1:]:
        run += v
        out.append(run)
    return out                                        # index 0 unused (0.0), 1..days


# -- month end -------------------------------------------------------------------------------------------
def month_end(snap, today, table):
    cur = f"{today.year:04d}-{today.month:02d}"
    days, d = month_days(today.year, today.month), today.day
    big = big_threshold(table)
    habit, bigs = _expenses_by_day(snap, cur, big)
    h_cum, b_cum = _cum(habit), _cum(bigs)
    all_cum = [h + b for h, b in zip(h_cum, b_cum)]
    habit_so, big_so = h_cum[d], b_cum[d]

    hist = []
    for r in table[-4:]:
        hb, bb = _expenses_by_day(snap, r["month"], big)
        hc = _cum(hb)
        total = hc[-1]
        if total > 0:
            hist.append({"month": r["month"], "frac": [0.0] + [hc[min(x, len(hc) - 1)] / total for x in range(1, days + 1)],
                         "total": total, "big": sum(bb)})
    fracs_today = [h["frac"][d] for h in hist]
    avg_big = (sum(h["big"] for h in hist) / len(hist)) if hist else 0.0
    big_months = sum(1 for h in hist if h["big"] > 0)
    exp_big_more = max(0.0, avg_big - big_so) if hist and big_months * 2 >= len(hist) else 0.0

    if len(hist) >= 2 and d >= 5 and median(fracs_today) > 0.12:
        f_med, f_lo, f_hi = median(fracs_today), min(fracs_today), max(fracs_today)
        habit_end = habit_so / f_med
        habit_low, habit_high = habit_so / max(f_hi, 0.12), habit_so / max(f_lo, 0.12)
        method = "profile"
        profile = [0.0] + [median([h["frac"][x] for h in hist]) for x in range(1, days + 1)]
    elif d >= 5 and habit_so > 0:
        habit_end = habit_so / d * days
        habit_low, habit_high = habit_end * 0.8, habit_end * 1.25
        method = "run-rate"
        profile = [x / days for x in range(days + 1)]
    else:
        avg_habit = (sum(h["total"] for h in hist) / len(hist)) if hist else habit_so / max(d, 1) * days
        habit_end, habit_low, habit_high = avg_habit, avg_habit * 0.8, avg_habit * 1.25
        method = "average"
        profile = [x / days for x in range(days + 1)]
    end = max(all_cum[d], habit_end + big_so + exp_big_more)
    low = max(all_cum[d], habit_low + big_so + exp_big_more)
    high = max(end, habit_high + big_so + exp_big_more)

    def curve(target):
        p0 = profile[d]
        span = (1 - p0) if p0 < 0.999 else 1.0
        return [all_cum[d] + (target - all_cum[d]) * (min(1.0, max(0.0, (profile[x] - p0) / span)))
                for x in range(d, days + 1)]

    avg_curve = []
    if hist:
        for x in range(1, days + 1):
            vals = []
            for r in table[-4:]:
                hb, bb = _expenses_by_day(snap, r["month"], big)
                vals.append(_cum([a + b for a, b in zip(hb, bb)])[min(x, len(hb) - 1)])
            avg_curve.append(sum(vals) / len(vals))
    cap = sum(abs(b["amount"]) for b in snap["budgets"] if b["cat"] != "Income" and b["amount"] != 0
              and _is_expense(snap, b["cat"]))
    incomes = [r["income"] for r in table[-6:] if r["income"] > 0]
    typ_income = median(incomes) if incomes else 0.0
    inc_so = sum(t["amount"] for t in snap["txs"] if t["type"] == "Income" and t["date"].startswith(cur))
    debt_so = sum(-t["amount"] for t in snap["txs"] if t["type"] == "Debt" and t["date"].startswith(cur))
    save_so = sum(-t["amount"] for t in snap["txs"] if t["type"] == "Savings" and t["date"].startswith(cur))
    debt_typ = sum(r["debt"] for r in table[-3:]) / max(1, len(table[-3:]))
    save_typ = sum(r["saved"] for r in table[-3:]) / max(1, len(table[-3:]))
    exp_income = max(inc_so, typ_income)
    leftover = exp_income - end - max(debt_so, debt_typ) - max(save_so, save_typ)
    return {"month": cur, "day": d, "days": days, "method": method, "spent_so_far": _r(all_cum[d]),
            "end": _r(end), "low": _r(low), "high": _r(high), "budget": _r(cap),
            "over_budget_by": _r(end - cap) if cap and end > cap else 0,
            "per_day_to_hold_budget": _r(max(0.0, cap - all_cum[d]) / max(1, days - d + 1)) if cap else 0,
            "expected_big_more": _r(exp_big_more), "income_so_far": _r(inc_so), "income_expected": _r(exp_income),
            "leftover_expected": _r(leftover), "history_months": len(hist),
            "actual": [_r(v) for v in all_cum[1:d + 1]],
            "projection": [_r(v) for v in curve(end)], "low_curve": [_r(v) for v in curve(low)],
            "high_curve": [_r(v) for v in curve(high)], "avg_curve": [_r(v) for v in avg_curve]}


def _is_expense(snap, cat):
    return any(c["cat"] == cat and c["type"] == "Expense" for c in snap["cats"])


# -- next months -----------------------------------------------------------------------------------------
def next_months(table, cur, k=3, me=None):
    """History, then this month (its own month-end projection, so the two screens agree), then the next k months."""
    if len(table) < MIN_MONTHS:
        return None
    exp_f, exp_b = project([r["expense"] for r in table], k)
    inc_vals = [r["income"] for r in table[-6:]]
    inc_level = median([v for v in inc_vals if v > 0] or [0.0])
    inc_spread = max(pstdev(inc_vals) if len(inc_vals) > 1 else 0.0, 0.03 * inc_level)
    fut = []
    if me and me["spent_so_far"]:
        inc = me["income_expected"] or inc_level
        fut.append({"month": cur, "income": _r(inc), "expense": me["end"], "expense_band": _r((me["high"] - me["low"]) / 2),
                    "income_band": 0, "net": _r(inc - me["end"]), "current": True})
    for i, (e, b) in enumerate(zip(exp_f, exp_b), 1):
        fut.append({"month": add_months(cur, i), "income": _r(inc_level), "expense": _r(e), "expense_band": _r(b),
                    "income_band": _r(inc_spread), "net": _r(inc_level - e)})
    return {"history": [{"month": r["month"], "income": _r(r["income"]), "expense": _r(r["expense"])} for r in table[-5:]],
            "forecast": fut}


# -- categories -----------------------------------------------------------------------------------------
def category_outlook(snap, table, top=7):
    if len(table) < MIN_MONTHS:
        return None
    last = table[-4:]
    budgets = {b["cat"]: abs(b["amount"]) for b in snap["budgets"] if b["cat"] != "Income" and b["amount"]}
    names = {c["cat"] for r in last for c in [{"cat": k} for k in r["cats"]]} | set(budgets)
    names = [n for n in names if _is_expense(snap, n)]
    out = []
    colors = reports.cat_colors(snap)
    total_recent = sum(r["expense"] for r in last) or 1.0
    for n in names:
        series = [r["cats"].get(n, 0.0) for r in last]
        f = wmean(series)
        if f <= 0 and not budgets.get(n):
            continue
        rising = False
        if len(series) >= 4:
            a, b = sum(series[-2:]) / 2, sum(series[:-2]) / 2
            rising = b > 0 and a > 1.15 * b and (a - b) > 0.02 * (total_recent / len(last))
        out.append({"category": n, "forecast": _r(f), "budget": _r(budgets.get(n, 0)),
                    "over": bool(budgets.get(n)) and f > budgets[n], "rising": rising,
                    "last": _r(series[-1]), "color": colors.get(n, "6B7280")})
    out.sort(key=lambda r: -r["forecast"])
    return out[:top] or None


# -- weekday pattern and front-loading ----------------------------------------------------------------------
WEEK = ["Sat", "Sun", "Mon", "Tue", "Wed", "Thu", "Fri"]        # Persian week order


def weekday_profile(snap, today, table, window=120):
    big = big_threshold(table)
    try:
        end = today.togregorian()
    except Exception:
        return None
    start = end - __import__("datetime").timedelta(days=window)
    per_wd, seen_days = [0.0] * 7, [0] * 7
    first = None
    spend_by_date = defaultdict(float)
    for t in snap["txs"]:
        if t["type"] != "Expense" or -t["amount"] >= big:
            continue
        try:
            y, m, d = int(t["date"][:4]), int(t["date"][5:7]), int(t["date"][8:10])
            g = jdatetime.date(y, m, d).togregorian()
        except (ValueError, OverflowError):
            continue
        if start <= g <= end:
            spend_by_date[g] += -t["amount"]
            first = g if first is None or g < first else first
    if not first or (end - first).days < 21:
        return None
    day = first
    while day <= end:
        wd = (day.weekday() + 2) % 7                     # Saturday = 0
        seen_days[wd] += 1
        per_wd[wd] += spend_by_date.get(day, 0.0)
        day += __import__("datetime").timedelta(days=1)
    avg = [per_wd[i] / seen_days[i] if seen_days[i] else 0.0 for i in range(7)]
    mean_all = sum(avg) / 7 or 1.0
    top_i = max(range(7), key=lambda i: avg[i])
    # share of the month's habit spending in its first 10 days (a flat month would be about a third)
    early = tot = 0.0
    for t in snap["txs"]:
        if t["type"] == "Expense" and -t["amount"] < big and t["date"][:7] < f"{today.year:04d}-{today.month:02d}":
            tot += -t["amount"]
            if int(t["date"][8:10]) <= 10:
                early += -t["amount"]
    return {"labels": WEEK, "avg": [_r(v) for v in avg], "top": WEEK[top_i], "top_vs_avg": round(avg[top_i] / mean_all, 2),
            "early_share_pct": _r(100 * early / tot) if tot else None}


# -- goals and debts -------------------------------------------------------------------------------------
def _paid_into(snap, name, kind, months):
    v = 0.0
    for t in snap["txs"]:
        if t["type"] == kind and t["date"][:7] in months and str(t["desc"]).strip().lower() == name.strip().lower():
            v += -t["amount"]
    return v / len(months)


def goals_eta(snap, cur, table):
    from didbaan import insights
    goals = [g for g in snap.get("goals", []) if g["target"] > 0]
    if not goals:
        return None
    months = [add_months(cur, -i) for i in range(1, 4)]
    total_saved = sum(r["saved"] for r in table[-3:]) / max(1, len(table[-3:]))
    named = {g["name"]: _paid_into(snap, g["name"], "Savings", months) for g in goals}
    unassigned = max(0.0, total_saved - sum(named.values()))
    out = []
    for g in goals:
        remaining = max(0.0, g["target"] - g["current"])
        pace = named[g["name"]] + (unassigned / len(goals))
        left = None
        dl = insights._parse_deadline(g.get("date"))
        if dl:
            left = max(0, (dl[0] * 12 + dl[1]) - (int(cur[:4]) * 12 + int(cur[5:7])))
        need = math.ceil(remaining / pace) if remaining > 0 and pace > 0 else (0 if remaining <= 0 else None)
        out.append({"name": g["name"], "target": _r(g["target"]), "current": _r(g["current"]), "remaining": _r(remaining),
                    "pace": _r(pace), "months_needed": need, "months_to_deadline": left,
                    "on_track": None if (need is None or left is None) else need <= left,
                    "needed_per_month": _r(remaining / max(1, left)) if left is not None and remaining > 0 else None})
    return out


def debts_eta(snap, cur):
    debts = [d for d in snap.get("debts", []) if d["original"] > 0]
    if not debts:
        return None
    months = [add_months(cur, -i) for i in range(1, 4)]
    out = []
    for d in debts:
        pace = _paid_into(snap, d["name"], "Debt", months) or d["minpay"]
        need = 0 if d["current"] <= 0 else (min(120, math.ceil(d["current"] / pace)) if pace > 0 else None)
        out.append({"name": d["name"], "current": _r(d["current"]), "original": _r(d["original"]), "pace": _r(pace),
                    "months_needed": need})
    return out


# -- putting it together ---------------------------------------------------------------------------------
def build(snap, today):
    """Everything the forecast screens and charts need. JSON-safe. `enough` is False with under 3 full months."""
    cur = f"{today.year:04d}-{today.month:02d}"
    table = month_table(snap, cur)
    fc = {"month": cur, "months_of_history": len(table), "enough": len(table) >= MIN_MONTHS}
    fc["month_end"] = month_end(snap, today, table) if snap["txs"] else None
    fc["months"] = next_months(table, cur, 3, fc["month_end"])
    fc["cats"] = category_outlook(snap, table)
    fc["weekday"] = weekday_profile(snap, today, table)
    fc["goals"] = goals_eta(snap, cur, table)
    fc["debts"] = debts_eta(snap, cur)
    fc["notes"] = notes(fc)
    return fc


def notes(fc):
    """Plain-language observations computed from the forecast (used under the charts and as the no-AI fallback)."""
    out = []
    me = fc.get("month_end")
    m = lambda x: f"{int(x):,}"
    if me and me["spent_so_far"]:
        txt = f"On this pace the month ends near {m(me['end'])} of spending (range {m(me['low'])} to {m(me['high'])})."
        if me["budget"]:
            txt += (f" That is {m(me['over_budget_by'])} over the budget; about {m(me['per_day_to_hold_budget'])} a day "
                    "holds it." if me["over_budget_by"] else " That stays inside the budget.")
        out.append(txt)
        if me["income_expected"]:
            out.append(f"Expected left over after spending, debt payments and saving: {m(me['leftover_expected'])}.")
    cats = fc.get("cats") or []
    over = [c for c in cats if c["over"]][:2]
    if over:
        out.append("Likely over budget next month: " + ", ".join(
            f"{c['category']} ({m(c['forecast'])} vs {m(c['budget'])})" for c in over) + ".")
    rising = [c for c in cats if c["rising"]][:2]
    if rising:
        out.append("Rising for two months: " + ", ".join(c["category"] for c in rising) + ".")
    wd = fc.get("weekday")
    if wd and wd["top_vs_avg"] >= 1.3:
        out.append(f"{wd['top']} is your costliest day, about {wd['top_vs_avg']}x an average day.")
    if wd and wd.get("early_share_pct") and wd["early_share_pct"] >= 45:
        out.append(f"{wd['early_share_pct']}% of everyday spending happens in the first 10 days of the month.")
    for g in (fc.get("goals") or []):
        if g["on_track"] is False:
            out.append(f"{g['name']}: at the current pace it needs {g['months_needed']} months but the target date is "
                       f"{g['months_to_deadline']} away; about {m(g['needed_per_month'])} a month would do it.")
    return out[:6]
