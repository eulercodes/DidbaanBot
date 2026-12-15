"""Telegram HTML message builders (parse_mode=HTML). All user text is escaped here.

Styling used (all available to ordinary bots, no Telegram Premium needed):
  bold / underline / italic     headings and emphasis
  <blockquote>                  cards
  <blockquote expandable>       long detail that stays collapsed until tapped
  <pre><code class="language-diff">   Telegram's code highlighter colours "+" lines green and
                                "-" lines red, which gives money in and out their colours
Telegram does not allow code or pre inside a blockquote, so those are never nested.
"""
from didbaan import reports
from didbaan.util import bar, esc, fmt, money, trunc

TX_TYPES = {"expense": "Expense", "income": "Income", "debt": "Debt", "saving": "Savings"}


def diff_block(lines):
    return '<pre><code class="language-diff">' + esc("\n".join(lines)) + "</code></pre>"


def mark(value, good=True):
    """Diff prefix: '+' green, '-' red, ' ' neutral."""
    if not value:
        return " "
    return "+" if (value > 0) == good else "-"


def heading(text):
    return f"<b><u>{esc(text)}</u></b>"


# -- menu card and month summary ------------------------------------------------------------
def status_html(today, s, safe, title=None):
    out = [f"{heading(title or 'Didbaan')}  <code>{fmt(today)}</code>"]
    if safe["cap"]:
        lines = [f"Spent <b>{money(safe['spent'])}</b> of {money(safe['cap'])}  ({safe['pct'] * 100:.0f}%)",
                 bar(safe["pct"], 16)]
        if safe["left"] > 0:
            lines.append(f"Left <b>{money(safe['left'])}</b>  |  about {money(round(safe['per_day']))} "
                         f"a day for {safe['days_left']} days")
        else:
            lines.append("<b>Over the monthly budget</b>")
        lines.append(f"Income {money(s['income'])}  |  Net {money(s['net'])}")
        if s.get("balance") is not None:
            lines.append(f"Balance <b>{money(s['balance'])}</b>  <i>(carried over + this month)</i>")
        out.append("<blockquote>" + "\n".join(lines) + "</blockquote>")
    return "\n".join(out)


def summary_html(s, safe=None):
    rows = [(mark(s["income"]), "Income", s["income"]),
            (mark(s["expense"], good=False), "Expenses", s["expense"]),
            (" ", "Debt payments", s["debt"]),
            (" ", "Savings", s["savings"]),
            (mark(s["net"]), "Net", s["net"])]
    if s.get("balance") is not None:
        rows.append((mark(s["balance"]), "Balance", s["balance"]))
    lines = [f"{p} {n:<14}{money(v):>15}" for p, n, v in rows]
    out = [f"{heading('Month ' + s['month'])}  <i>{s['count']} entries</i>", diff_block(lines)]
    if s["usage"]:
        bl = []
        for u in s["usage"]:
            over = u["type"] == "Expense" and u["pct"] > 1
            near = u["type"] == "Expense" and 0.85 < u["pct"] <= 1
            bl.append(f"{'-' if over else ('!' if near else ' ')} {u['cat']:<13}"
                      f"{bar(u['pct'], 8)} {u['pct'] * 100:>4.0f}%")
        out += ["<b>Budget used</b>", diff_block(bl)]
    if safe and safe["cap"]:
        out.append(f"<i>Left to spend {money(safe['left'])}, about "
                   f"{money(round(safe['per_day']))} a day.</i>")
    return "\n".join(out)


# -- flows ---------------------------------------------------------------------------------------
def is_tx(f):
    return f["kind"] in TX_TYPES or f["kind"] == "repeat" or (f["kind"] == "bill" and f.get("log"))


def signed(f):
    return f["amount"] if f["ttype"] == "Income" else -f["amount"]


def amount_line(ttype, amount):
    """The coloured amount line: green for income, red for expenses, neutral for debt and savings."""
    prefix = {"Income": "+", "Expense": "-"}.get(ttype, " ")
    return f"{prefix} {money(abs(amount))}"


def breadcrumb(f):
    bits = []
    for key in ("debt", "goal", "bill", "budget"):
        if f.get(key):
            bits.append(esc(f[key].get("name") or f[key].get("cat")))
    if f.get("category") and f["kind"] not in ("debt", "saving"):
        bits.append(esc(f["category"] + (f" / {f['sub']}" if f.get("sub") else "")))
    elif f.get("sub"):
        bits.append(esc(f["sub"]))
    if f.get("desc"):
        bits.append(esc(f["desc"]))
    if f.get("amount") is not None and "amount" in f:
        bits.append(f"<b>{money(f['amount'])}</b>")
    if f.get("r_day"):
        bits.append(f"day {f['r_day']}")
    if f.get("date"):
        bits.append(esc(f["date"]))
    return "<blockquote>" + "  |  ".join(bits) + "</blockquote>\n" if bits else ""


def date_line(label, value, greg):
    note = f"  <i>(from Gregorian {esc(greg)})</i>" if greg else ""
    return f"{label}: <b>{esc(value)}</b>{note}"          # no <code> here: it is used inside blockquotes


def confirm_html(f):
    k = f["kind"]
    if is_tx(f):
        card = []
        if k == "bill":
            card.append(f"Mark paid: <b>{esc(f['bill']['name'])}</b>")
        card += [date_line("Date", f["date"], f.get("date_greg")), f"Type: {esc(f['ttype'])}",
                 f"Category: <b>{esc(f['category'])} / {esc(f['sub'])}</b>",
                 f"Description: {esc(f.get('desc') or '-')}"]
        lines = [amount_line(f["ttype"], f["amount"])]
        if k == "debt":
            after = max(0, f["debt"]["current"] - f["amount"])
            lines.append(f"  {f['debt']['name']}: {money(f['debt']['current'])} -> {money(after)}")
        if k == "saving":
            g = f["goal"]
            lines.append(f"  {g['name']}: {money(g['current'])} -> {money(g['current'] + f['amount'])}")
        return "<blockquote>" + "\n".join(card) + "</blockquote>\n" + diff_block(lines)
    if k == "bill":
        return f"Mark <b>{esc(f['bill']['name'])}</b> as paid for this month."
    if k == "budget":
        b = f["budget"]
        return (f"Monthly budget for <b>{esc(b['cat'])}</b>\n"
                + diff_block([f"- {money(abs(b['amount']))}", f"+ {money(f['budget_amount'])}"]))
    if k == "add_debt":
        return ("<blockquote>" + "\n".join([
            f"New debt: <b>{esc(f['d_name'])}</b>", f"Original: {money(f['d_original'])}",
            f"Current: {money(f['d_current'])}", f"Min payment: {money(f['d_min'])}",
            f"Interest: {f['d_rate'] * 100:g}%", f"Due day: {f['d_due'] or '-'}"]) + "</blockquote>")
    if k == "add_goal":
        return ("<blockquote>" + "\n".join([
            f"New goal: <b>{esc(f['g_name'])}</b>", f"Target: {money(f['g_target'])}",
            f"Saved so far: {money(f['g_current'])}",
            date_line("Target date", f["g_date"], f.get("g_date_greg")) if f["g_date"]
            else "Target date: -"]) + "</blockquote>")
    if k == "add_bill":
        return ("<blockquote>" + "\n".join([
            f"New bill: <b>{esc(f['b_name'])}</b>", f"Due day: {f['b_due']}",
            f"Amount: {money(f['b_amount'])}"]) + "</blockquote>")
    if k == "add_recurring":
        from didbaan.engine.flows import first_run_text
        mode = "posted by itself" if f["r_mode"] == "auto" else "I ask you to confirm"
        card = [f"Every month on day <b>{f['r_day']}</b>", f"Type: {esc(f['ttype'])}",
                f"Category: <b>{esc(f['category'])} / {esc(f['sub'])}</b>", f"Description: {esc(f.get('desc') or '-')}",
                f"When it is due: {mode}"]
        return ("<blockquote>" + "\n".join(card) + "</blockquote>\n" + diff_block([amount_line(f["ttype"], f["amount"])])
                + f"\n<i>{first_run_text(f['r_day'])}</i>")
    if k == "add_sub":
        return f"New sub-category <b>{esc(f['sub_name'])}</b> under {esc(f['category'])}."
    if k == "add_category":
        return ("<blockquote>" + "\n".join([
            f"New category: <b>{esc(f['c_name'])}</b>", f"First sub-category: {esc(f['c_sub'])}",
            f"Monthly budget: {money(f['c_budget'])}"]) + "</blockquote>\n"
            "<i>It gets its own budget row and shows up in the charts.</i>")
    return ""


def receipt_html(f, desc, amount, extra_lines, alert, by=None):
    lines = [amount_line(f["ttype"], amount)] + [f"  {x}" for x in extra_lines]
    out = [f"{heading('Saved')}",
           f"<blockquote>{esc(f['category'])} / {esc(f['sub'])}\n{esc(desc) or '-'}\n"
           f"{esc(f['date'])}</blockquote>",
           diff_block(lines),
           ]
    if by:
        out.append(f"<i>Added by {esc(by)}.</i>")
    if alert:
        out.append(f"<b>Heads up:</b> {esc(alert)}")
    return "\n".join(out)


# -- lists -----------------------------------------------------------------------------------------
def debts_goals_html(snap):
    out = [heading("Debts")]
    rows, notes, total_left = [], [], 0.0
    for d in snap["debts"]:
        v = reports.debt_view(d)
        total_left += d["current"]
        tail = "paid off" if d["current"] <= 0 else f"{v['pct'] * 100:>3.0f}%"
        rows.append(f"{d['name'][:16]:<16} {bar(v['pct'], 10)} {tail}")
        if d["current"] > 0:
            bits = [f"left {money(d['current'])}"]
            if d["minpay"]:
                bits.append(f"min {money(d['minpay'])}")
            if d["due"]:
                bits.append(f"due day {d['due']}")
            if v["months"]:
                bits.append(f"about {v['months']} months at the minimum")
            notes.append(f"<b>{esc(d['name'])}</b>: " + ", ".join(bits))
    out.append("<pre>" + esc("\n".join(rows)) + "</pre>")
    if notes:
        out.append("<blockquote expandable>" + "\n".join(notes) + "</blockquote>")
    out.append(f"<i>Total still owed: <b>{money(total_left)}</b></i>")
    out += ["", heading("Goals")]
    grows, gnotes = [], []
    for g in snap["goals"]:
        p = reports.goal_pct(g)
        grows.append(f"{g['name'][:16]:<16} {bar(p, 10)} {p * 100:>4.1f}%")
        gnotes.append(f"<b>{esc(g['name'])}</b>: {money(g['current'])} of {money(g['target'])}"
                      + (f", by {esc(g['date'])}" if g["date"] else ""))
    out.append("<pre>" + esc("\n".join(grows)) + "</pre>")
    if gnotes:
        out.append("<blockquote expandable>" + "\n".join(gnotes) + "</blockquote>")
    return "\n".join(out)


def entries_html(txs, title="Recent entries"):
    if not txs:
        return f"{heading(title)}\nNothing found."
    lines = []
    for i, t in enumerate(txs, 1):
        sign = "+" if t["amount"] > 0 else "-"
        lines.append(f"{sign} {i}. {t['date']} {t['sub'][:13]:<13}{money(abs(t['amount'])):>12}  {t['desc'][:18]}")
    return f"{heading(title)}\n{diff_block(lines)}"


def find_title(q, month):
    bits = [f'"{q}"' if q else "all entries"] + ([month] if month else [])
    return " in ".join(bits) if month else bits[0]


def find_html(q, month, sort_label, hits, start, size, net, page=None, pages=None):
    title = "Search: " + find_title(q, month)
    if not hits:
        return f"{heading(title)}\nNothing found."
    chunk = hits[start:start + size]
    lines = []
    for i, t in enumerate(chunk, start + 1):
        sign = "+" if t["amount"] > 0 else "-"
        lines.append(f"{sign} {i}. {t['date']} {t['sub'][:13]:<13}{money(abs(t['amount'])):>12}  {t['desc'][:18]}")
    where = f"page {page + 1} of {pages}" if pages else f"first {len(chunk)}"
    return (f"{heading(title)}  <i>{len(hits)} found, {where}, {esc(sort_label)}</i>\n{diff_block(lines)}\n"
            f"<i>Net of all {len(hits)}: <b>{money(net)}</b></i>")


def sum_html(q, month, s):
    title = "Sum: " + find_title(q, month)
    if not s["count"]:
        return f"{heading(title)}\nNothing found."
    rows = [(mark(s["income"]), "Income", s["income"]),
            (mark(s["expense"], good=False), "Expenses", s["expense"]),
            (mark(s["net"]), "Net", s["net"]),
            (" ", "Average", s["average"])]
    out = [f"{heading(title)}  <i>{s['count']} entries</i>",
           diff_block([f"{p} {n:<10}{money(v):>18}" for p, n, v in rows])]
    big = s["largest"]
    if big:
        out.append(f"<i>Largest: {money(abs(big['amount']))} on {esc(big['date'])} ({esc(big['desc'][:30] or big['sub'])})</i>")
    if len(s["by_month"]) > 1:
        out += ["<b>By month</b>", diff_block([f"{'+' if v > 0 else '-' if v < 0 else ' '} {m:<8}{money(abs(v)):>16}"
                                               for m, v in s["by_month"][-24:]])]
    if len(s["by_cat"]) > 1:
        out += ["<b>By category</b>", diff_block([f"{'+' if v > 0 else '-' if v < 0 else ' '} {c[:14]:<15}{money(abs(v)):>12}"
                                                  for c, v in s["by_cat"][:15]])]
    return "\n".join(out)


def history_html(txs, start, total, page, pages):
    """One page of the history. `start` is the number of entries on earlier pages, so the numbers
    keep counting (11, 12, ...) and match the Delete buttons."""
    if not txs:
        return f"{heading('History')}\nNo entries yet."
    lines = []
    for i, t in enumerate(txs, start + 1):
        sign = "+" if t["amount"] > 0 else "-"
        lines.append(f"{sign} {i}. {t['date']} {t['sub'][:13]:<13}{money(abs(t['amount'])):>12}  {t['desc'][:18]}")
    return (f"{heading('History')}  <i>{start + 1}-{start + len(txs)} of {total}  |  page {page + 1}/{pages}</i>\n"
            f"{diff_block(lines)}")


def reminders_html(msgs):
    return heading("Reminders") + "\n" + "\n".join(f"<blockquote>{m}</blockquote>" for m in msgs)


def help_html(admin=False):
    cmds = ["/start  main menu", "/summary [1405-07]  month numbers", "/dashboard [1405-07]  charts",
            "/debts  debts and goals", "/history  all entries, 10 at a time", "/insights  coaching: week, month or all",
            "/find word  search entries", "/undo  undo your last entry", "/budgets  your budgets, members, invites",
            "/join CODE  join somebody's budget", "/new  start another budget", "/link  use this account on a second app",
            "/account  reminders, linked apps, delete account", "/export  all your data as a file",
            "/check  look for problems in the data", "/whoami  your id on this app"]
    if admin:
        cmds.append("/admin  usage numbers (operators only)")
    return (heading("Commands") + "\n<blockquote expandable>" + "\n".join(esc(c) for c in cmds)
            + "</blockquote>\n<i>Dates can be Jalali or Gregorian (2026-10-30); both are accepted.</i>")


# -- forecast captions -------------------------------------------------------------------------------------
def forecast_html(fc, kind="all"):
    """Caption under a forecast chart (kept short: a photo caption holds about 1000 characters)."""
    m = money
    me, nm = fc.get("month_end"), fc.get("months")
    if kind == "month":
        if not me or not me["spent_so_far"]:
            return f"{heading('Month-end forecast')}\n<i>No spending logged this month yet.</i>"
        how = {"profile": f"from how your last {me['history_months']} months filled up by day {me['day']}",
               "run-rate": "from this month's daily pace (not enough past months yet)",
               "average": "from your usual month (it is early in the month)"}[me["method"]]
        rows = [f"  Spent so far     {m(me['spent_so_far']):>14}", f"+ Forecast        {m(me['end']):>14}",
                f"  Likely range     {m(me['low']) + ' - ' + m(me['high']):>14}"]
        if me["budget"]:
            rows.append(f"{'-' if me['over_budget_by'] else ' '} Budget           {m(me['budget']):>14}")
        out = [f"{heading('Month-end forecast')}  <i>{esc(me['month'])}</i>", diff_block(rows)]
        if me["budget"]:
            out.append(f"Over budget by <b>{m(me['over_budget_by'])}</b> on this pace. About <b>{m(me['per_day_to_hold_budget'])}</b> a day "
                       "holds it." if me["over_budget_by"] else
                       f"On track. About <b>{m(me['per_day_to_hold_budget'])}</b> a day is left to spend within budget.")
        if me["income_expected"]:
            out.append(f"Expected left over: <b>{m(me['leftover_expected'])}</b> <i>(income, debts and saving counted)</i>")
        out.append(f"<i>Worked out {esc(how)}.</i>")
        return "\n".join(out)
    if kind == "months":
        if not nm:
            return f"{heading('Outlook')}\n<i>Needs at least 3 full months of entries.</i>"
        rows = [f"{'*' if f.get('current') else ' '} {f['month']}  spend {short(f['expense'])} (+-{short(f['expense_band'])})  "
                f"net {short(f['net'])}" for f in nm["forecast"]]
        return (f"{heading('Outlook: this month and the next 3')}\n" + diff_block(rows) +
                "\n<i>* = this month, from its pace so far. After that: recent months, weighted to the latest, plus "
                "half the trend; income is your usual month. The bars show the likely range.</i>")
    if kind == "cats":
        cats = fc.get("cats")
        if not cats:
            return f"{heading('Categories')}\n<i>Needs at least 3 full months of entries.</i>"
        rows = [f"{'-' if c['over'] else ' '} {trunc(c['category'], 14):<14}{short(c['forecast']):>7}"
                + (f" / {short(c['budget'])}" if c["budget"] else "") + ("  rising" if c["rising"] else "") for c in cats]
        return (f"{heading('Next month by category')}\n" + diff_block(rows) +
                "\n<i>Red lines are expected to go over their budget.</i>")
    if kind == "goals":
        goals = fc.get("goals")
        if not goals:
            return f"{heading('Goals')}\n<i>No goals yet.</i>"
        rows = []
        for g in goals:
            need = "done" if g["months_needed"] == 0 else (f"{g['months_needed']} mo" if g["months_needed"] else "no saving yet")
            rows.append(f"{'-' if g['on_track'] is False else ' '} {trunc(g['name'], 16):<16}{need:>12}")
        return (heading("Goals at today's pace") + "\n" + diff_block(rows) +
                "\n<i>Pace = what you put into each goal over the last 3 months. The black mark is the target date.</i>")
    if kind == "debts":
        debts = fc.get("debts")
        if not debts:
            return f"{heading('Debts')}\n<i>No debts.</i>"
        rows = [f"  {trunc(d['name'], 16):<16}{(str(d['months_needed']) + ' mo') if d['months_needed'] else 'done':>10}" for d in debts]
        return (heading("Debts at today's pace") + "\n" + diff_block(rows) +
                "\n<i>Months to pay off at what you paid over the last 3 months (or the minimum). Interest is not included.</i>")
    if kind == "weekday":
        wd = fc.get("weekday")
        if not wd:
            return f"{heading('Weekdays')}\n<i>Needs about 3 weeks of entries.</i>"
        out = [heading("Spending by weekday"),
               f"Costliest day: <b>{esc(wd['top'])}</b>, about {wd['top_vs_avg']}x an average day."]
        if wd.get("early_share_pct") is not None:
            out.append(f"{wd['early_share_pct']}% of everyday spending falls in the first 10 days of a month "
                       "<i>(an even month would be about 33%)</i>.")
        return "\n".join(out + ["<i>Big one-off payments are left out.</i>"])
    # all charts: the headline notes
    if not fc.get("enough") and not me:
        return f"{heading('Forecast')}\n<i>Needs entries first, and at least 3 full months for the longer outlook.</i>"
    notes = fc.get("notes") or []
    out = [heading(f"Forecast  {fc.get('month', '')}")]
    out += [f"- {esc(n)}" for n in notes[:4]] or ["<i>Nothing stands out yet.</i>"]
    if not fc.get("enough"):
        out.append(f"<i>Only {fc['months_of_history']} full month(s) of history: the longer outlook needs 3.</i>")
    return "\n".join(out)


def short(x):
    from didbaan.util import short_money
    return short_money(x)
