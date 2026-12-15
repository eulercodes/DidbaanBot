"""The step-by-step forms (add an expense, pay a debt, ...): what each step asks, what it offers, how input is read.
Pure logic: no database and no platform."""
from datetime import timedelta

from didbaan import reports, views
from didbaan.util import (
    S,
    date_hint,
    esc,
    fmt,
    money,
    occurrence,
    parse_amount,
    parse_amount0,
    parse_date,
    parse_date_info,
    parse_day,
    parse_desc,
    parse_name,
    parse_rate,
    today_j,
    trunc,
    uniq,
)

TX_KINDS = views.TX_TYPES
TX_STEPS = ["category", "sub", "desc", "amount", "date", "confirm"]
FLOWS = {
    "expense": list(TX_STEPS),
    "income": list(TX_STEPS),
    "debt": ["debt", "amount", "sub", "desc", "date", "confirm"],
    "saving": ["goal", "amount", "sub", "desc", "date", "confirm"],
    "repeat": ["amount", "date", "confirm"],
    "bill": ["bill", "bill_action"],
    "budget": ["budget_cat", "budget_amount", "confirm"],
    "add_debt": ["d_name", "d_original", "d_current", "d_min", "d_rate", "d_due", "confirm"],
    "add_goal": ["g_name", "g_target", "g_current", "g_date", "confirm"],
    "add_bill": ["b_name", "b_due", "b_amount", "confirm"],
    "add_sub": ["category", "sub_name", "confirm"],
    "add_category": ["c_name", "c_sub", "c_budget", "confirm"],
    "add_recurring": ["rtype", "category", "sub", "desc", "amount", "r_day", "r_mode", "confirm"],
}
LABEL = {"expense": "Add expense", "income": "Add income", "debt": "Pay a debt",
         "saving": "Save to a goal", "repeat": "Repeat an entry", "bill": "Bills",
         "budget": "Edit budget", "add_debt": "Add a debt", "add_goal": "Add a goal",
         "add_bill": "Add a bill", "add_sub": "Add a sub-category", "add_category": "Add a category",
         "add_recurring": "Add a recurring entry"}
PICK_ONLY = {"category", "sub", "debt", "goal", "bill", "bill_action", "budget_cat", "rtype", "r_mode", "confirm"}

PROMPTS = {
    "amount": "Enter the amount, or tap a suggestion. Examples: 150000, 150k, 1.2m",
    "category": "Choose a category:",
    "sub": "Choose a sub-category:",
    "desc": "Enter a description, or tap one.",
    "date": "Choose the date, or type one.",
    "debt": "Which debt?",
    "goal": "Which goal?",
    "bill": "Which bill?",
    "bill_action": "What do you want to do?",
    "budget_cat": "Which category budget do you want to change?",
    "budget_amount": "Enter the new monthly budget as a positive number.",
    "d_name": "Name of the new debt:",
    "d_original": "Original balance:",
    "d_current": "Current balance:",
    "d_min": "Minimum payment per month:",
    "d_rate": "Interest rate in percent (for example 3):",
    "d_due": "Due day of the month (1-31). Used for reminders.",
    "g_name": "Name of the new goal:",
    "g_target": "Target amount:",
    "g_current": "Amount saved so far:",
    "g_date": "Target date, or tap Skip.",
    "b_name": "Name of the bill:",
    "b_due": "Due day of the month (1-31):",
    "b_amount": "Usual amount:",
    "sub_name": "Name of the new sub-category:",
    "c_name": "Name of the new category:",
    "c_sub": "Name of its first sub-category:",
    "c_budget": "Monthly budget for it (a positive number, or tap No budget):",
    "rtype": "What kind of entry repeats every month?",
    "r_day": "Day of the month it happens (1-31). A shorter month uses its last day.",
    "r_mode": "What should I do on that day?",
}

# step -> (key stored in the flow, parser, message when the text is not understood)
BAD_NUM = "Please send a positive number."
TEXT_STEPS = {
    "amount": ("amount", parse_amount, "I could not read that amount. Try 150000 or 150k."),
    "desc": ("desc", parse_desc, "Please send a short text."),
    "date": ("date", parse_date, "__date__"),
    "budget_amount": ("budget_amount", parse_amount, BAD_NUM),
    "d_name": ("d_name", parse_name, "Please send a name (up to 60 characters)."),
    "d_original": ("d_original", parse_amount, BAD_NUM),
    "d_current": ("d_current", parse_amount0, "Please send a number."),
    "d_min": ("d_min", parse_amount0, "Please send a number."),
    "d_rate": ("d_rate", parse_rate, "Please send a percentage between 0 and 100."),
    "d_due": ("d_due", parse_day, "Please send a day between 1 and 31."),
    "g_name": ("g_name", parse_name, "Please send a name (up to 60 characters)."),
    "g_target": ("g_target", parse_amount, BAD_NUM),
    "g_current": ("g_current", parse_amount0, "Please send a number."),
    "g_date": ("g_date", parse_date, "__date__"),
    "b_name": ("b_name", parse_name, "Please send a name (up to 60 characters)."),
    "b_due": ("b_due", parse_day, "Please send a day between 1 and 31."),
    "b_amount": ("b_amount", parse_amount0, "Please send a number."),
    "sub_name": ("sub_name", parse_name, "Please send a name (up to 60 characters)."),
    "c_name": ("c_name", parse_name, "Please send a name (up to 60 characters)."),
    "c_sub": ("c_sub", parse_name, "Please send a name (up to 60 characters)."),
    "c_budget": ("c_budget", parse_amount0, "Please send a number."),
    "r_day": ("r_day", parse_day, "Please send a day between 1 and 31."),
}


def cal_label(f):
    return f"Numbers: {'Jalali' if f.get('cal', 'j') == 'j' else 'Gregorian'} (switch)"


def options_for(step, f):
    """Buttons for a step: list of (label, value). Suggestions come from the sheet history."""
    cats, hist = f.get("cats", []), f.get("hist")
    if step == "category":
        if f["kind"] == "add_sub":
            names = uniq(c["cat"] for c in cats)
        else:
            names = uniq(c["cat"] for c in cats if c["type"] == f["ttype"])
            if hist:
                names.sort(key=lambda n: -hist["cats"].get(n, 0))
        return [(n, n) for n in names]
    if step == "sub":
        subs = [c["sub"] for c in cats if c["cat"] == f.get("category") and c["type"] == f["ttype"]]
        if hist:
            subs.sort(key=lambda s: -hist["subs"].get((f["category"], s), 0))
        return [(s, s) for s in subs]
    if step == "desc":
        default = f.get("default_desc")
        opts = [(f"Use: {trunc(default, 24)}" if default else "Skip", ("skip",))]
        if hist and f.get("category") and f.get("sub"):
            opts += [(trunc(d, 28), ("desc", d)) for d in reports.top_descs(hist, f["category"], f["sub"])]
        return opts
    if step == "amount":
        vals = [f["suggest"]] if f.get("suggest") else []
        if hist and f.get("category") and f.get("sub"):
            vals += [a for a in reports.top_amounts(hist, f["category"], f["sub"], str(f.get("desc", "")))
                     if a not in vals]
        return [(money(a), ("amt", a)) for a in vals[:4]]
    if step == "debt":
        return [(f"{d['name']} ({money(d['current'])})", i) for i, d in enumerate(f["debts"])]
    if step == "goal":
        return [(f"{g['name']} ({money(g['current'])} / {money(g['target'])})", i)
                for i, g in enumerate(f["goals"])]
    if step == "bill":
        return [(f"{b['name']} - {money(b['amount'])}" + (" (paid)" if b["paid"] else ""), i)
                for i, b in enumerate(f["bills"])]
    if step == "bill_action":
        return [("Mark as paid", "paid"), ("Mark as paid and log the expense", "paid_log")]
    if step == "budget_cat":
        return [(f"{b['cat']} ({money(abs(b['amount']))})", i) for i, b in enumerate(f["budgets"])]
    if step == "date":
        j = today_j()
        return [(f"Continue  {fmt(j)}", ("date", "today")),
                (f"Yesterday  {fmt(j - timedelta(days=1))}", ("date", "yesterday")),
                (cal_label(f), ("cal",))]
    if step == "d_current":
        return [("Same as original", ("same",))]
    if step == "d_rate":
        return [("No interest", ("zero",))]
    if step == "g_date":
        return [("Skip", ("skip",)), (cal_label(f), ("cal",))]
    if step == "d_due":
        return [("Skip", ("skip",))]
    if step == "g_current":
        return [("Nothing yet", ("zero",))]
    if step == "c_budget":
        return [("No budget", ("zero",))]
    if step == "rtype":
        return [("Expense (rent, subscriptions ...)", "Expense"), ("Income (salary ...)", "Income")]
    if step == "r_day":
        return [(f"Today's day ({today_j().day})", ("rday", today_j().day))]
    if step == "r_mode":
        return [("Post it by itself", "auto"), ("Ask me to confirm", "ask")]
    if step == "confirm":
        return [("Save", ("save",))]
    return []


def apply_pick(step, f, v):
    if step == "category":
        f["category"] = v
        f.pop("sub", None)
    elif step == "sub":
        f["sub"] = v
    elif step == "debt":
        d = f["debts"][v]
        f.update(debt=d, default_desc=d["name"], suggest=d["minpay"] or None)
    elif step == "goal":
        g = f["goals"][v]
        f.update(goal=g, default_desc=g["name"])
    elif step == "bill":
        b = f["bills"][v]
        f.update(bill=b, default_desc=b["name"], suggest=b["amount"] or None)
    elif step == "bill_action":
        base = f["steps"][:f["steps"].index("bill_action") + 1]
        if v == "paid_log":
            f.update(log=True, ttype="Expense")
            f["steps"] = base + ["category", "sub", "desc", "amount", "date", "confirm"]
        else:
            f["log"] = False
            f["steps"] = base + ["confirm"]
    elif step == "budget_cat":
        f["budget"] = f["budgets"][v]
    elif step == "rtype":
        f["ttype"] = v
        f.pop("category", None)
        f.pop("sub", None)
    elif step == "r_day":
        f["r_day"] = v[1]
    elif step == "r_mode":
        f["r_mode"] = v
    elif step == "desc":
        f["desc"] = S(v[1]) if v[0] == "desc" else S(f.get("default_desc", ""))
    elif step == "amount":
        f["amount"] = v[1]
    elif step == "date":
        if v == ("cal",):
            f["cal"] = "g" if f.get("cal", "j") == "j" else "j"
            return "__stay__"
        d = today_j()
        if v[1] == "yesterday":
            d = d - timedelta(days=1)
        f["date"] = fmt(d)
        f["date_greg"] = None
    elif step == "d_current":
        f["d_current"] = f["d_original"]
    elif step == "d_rate":
        f["d_rate"] = 0.0
    elif step == "d_due":
        f["d_due"] = None
    elif step == "g_current":
        f["g_current"] = 0
    elif step == "g_date":
        if v == ("cal",):
            f["cal"] = "g" if f.get("cal", "j") == "j" else "j"
            return "__stay__"
        f["g_date"], f["g_date_greg"] = "", None
    elif step == "c_budget":
        f["c_budget"] = 0
    return None


def apply_text(step, f, text):
    key, parser, err = TEXT_STEPS[step]
    if step in ("date", "g_date"):
        info = parse_date_info(text, f.get("cal", "j"))
        if not info:
            return err
        f[key], f[key + "_greg"] = info
        return None
    v = parser(text)
    if v is None:
        return err
    f[key] = v
    return None


def is_auto(step, f):
    return step in PICK_ONLY and step != "confirm" and len(options_for(step, f)) == 1


FILLED_KEY = {"category": "category", "sub": "sub", "desc": "desc", "amount": "amount", "date": "date"}


def skip_filled(f):
    """Moving forward in a flow that started from a bank message: steps whose value was read from the message
    are not asked again. Going Back still shows them, so every value can be corrected."""
    pre = f.get("prefilled")
    while pre and f["i"] < len(f["steps"]) - 1:
        step = f["steps"][f["i"]]
        if step in pre and f.get(FILLED_KEY.get(step, "")) not in (None, ""):
            f["i"] += 1
        else:
            break


def go_back(f):
    f["i"] = max(0, f["i"] - 1)
    while f["i"] > 0 and is_auto(f["steps"][f["i"]], f):
        f["i"] -= 1


def prompt_html(step, f):
    head = f"<b>{esc(f.get('label') or LABEL.get(f['kind'], ''))}</b>\n{views.breadcrumb(f)}"
    if f.get("notes"):                                        # e.g. "read by Gemini", "possible duplicate"
        head += "".join(f"<i>{esc(n)}</i>\n" for n in f["notes"])
    if step == "confirm":
        return f"{head}{views.confirm_html(f)}\n\nSave this?"
    body = esc(PROMPTS[step])
    if step in ("date", "g_date"):
        body += "\n" + date_hint(f.get("cal", "j"))
    if step == "amount" and f.get("debt"):
        body += f"\nCurrent balance: <b>{money(f['debt']['current'])}</b>"
    if step == "amount" and f.get("goal"):
        g = f["goal"]
        body += f"\nSaved so far: <b>{money(g['current'])}</b> of {money(g['target'])}"
    return f"{head}{body}"




# ----------------------------------------------------------------------------
# Loading and committing (blocking: the engine runs them in a worker thread)
# ----------------------------------------------------------------------------
class FlowError(Exception):
    """The form cannot start (nothing to pick from, ...); the message is shown to the person."""


def load_flow_data(store, kind, preset=None):
    f = {"kind": kind, "steps": list(FLOWS[kind]), "i": 0, "ttype": TX_KINDS.get(kind)}
    f["cats"] = store.categories()
    if kind in TX_KINDS or kind in ("repeat", "add_recurring"):
        f["hist"] = reports.history({"txs": store.tx_rows()})
    if kind in ("debt", "saving"):
        f["category"] = next((c["cat"] for c in f["cats"] if c["type"] == f["ttype"]), None)
        if f["category"] is None:
            raise FlowError(f"No '{f['ttype']}' sub-categories exist in your category list.")
    if kind == "debt":
        debts = store.debts()
        f["debts"] = [d for d in debts if d["current"] > 0] or debts
        if not f["debts"]:
            raise FlowError("There are no debts yet. Use More > Add a debt.")
    if kind == "saving":
        f["goals"] = store.goals()
        if not f["goals"]:
            raise FlowError("There are no goals yet. Use More > Add a goal.")
    if kind == "bill":
        f["bills"] = store.bills()
        if not f["bills"]:
            raise FlowError("There are no bills yet. Use More > Add a bill.")
    if kind == "budget":
        f["budgets"] = store.budgets()
    if kind == "repeat":
        f.update(ttype=preset["type"], category=preset["cat"], sub=preset["sub"],
                 desc=S(preset["desc"]), suggest=preset["amount"])
    return f


def first_run_text(day):
    """When a recurring entry that starts now will first happen."""
    t = today_j()
    this = occurrence(t.year, t.month, day)
    if this >= t:
        return f"The first one is on {fmt(this)}."
    y, m = (t.year, t.month + 1) if t.month < 12 else (t.year + 1, 1)
    return f"This month's day has passed, so the first one is on {fmt(occurrence(y, m, day))}."


def _extra_line(e):
    if e["kind"] == "debt":
        return f"{e['name']}: {money(e['old'])} -> {money(e['new'])}"
    return f"{e['name']}: {money(e['old'])} -> {money(e['new'])} of {money(e['target'])}"


def commit_tx(store, f, uid, who, shared, source="bot"):
    amount = views.signed(f)
    desc = str(f.get("desc") or "")
    debt = (f["debt"], f["amount"]) if f["kind"] == "debt" else None
    goal = (f["goal"], f["amount"]) if f["kind"] == "saving" else None
    res = store.add_entry(f["date"], f["category"], f["sub"], desc, amount, by=uid, source=source, debt=debt, goal=goal)
    alert = None
    if f["ttype"] == "Expense":
        alert = reports.alerts_for(store.snapshot(light=True), f["date"][:7], f["category"])
    return views.receipt_html(f, desc, amount, [_extra_line(e) for e in res["extra"]], alert,
                              by=who if shared else None)


def commit_flow(store, f, uid, who, shared):
    k = f["kind"]
    if k in TX_KINDS or k == "repeat":
        return commit_tx(store, f, uid, who, shared)
    if k == "bill":
        store.mark_bill(f["bill"]["row"], True)
        out = f"<b>{esc(f['bill']['name'])}</b> marked as paid."
        if f.get("log"):
            out += "\n\n" + commit_tx(store, f, uid, who, shared)
        return out
    if k == "budget":
        b = f["budget"]
        was_auto = store.budget_is_auto(b["row"])
        store.set_budget(b["row"], b["cat"], f["budget_amount"])
        out = f"Budget for <b>{esc(b['cat'])}</b> is now {money(f['budget_amount'])} per month."
        if was_auto:
            out += ("\n<i>It followed your debts' minimum payments; it is a fixed amount now.</i>")
        return out
    if k == "add_debt":
        store.add_debt(f["d_name"], f["d_original"], f["d_current"], f["d_min"], f["d_rate"], f["d_due"])
        return f"Debt <b>{esc(f['d_name'])}</b> added. Totals and the debt chart now include it."
    if k == "add_goal":
        store.add_goal(f["g_name"], f["g_target"], f["g_current"], f["g_date"])
        return f"Goal <b>{esc(f['g_name'])}</b> added. The goals chart now includes it."
    if k == "add_bill":
        store.add_bill(f["b_name"], f["b_due"], f["b_amount"])
        return f"Bill <b>{esc(f['b_name'])}</b> added."
    if k == "add_recurring":
        r = store.add_recurring(f["ttype"], f["category"], f["sub"], str(f.get("desc") or ""), f["amount"], f["r_day"],
                                f["r_mode"], by=uid, today=today_j())
        return (f"Recurring entry saved: <b>{esc(r['sub'])}</b> {money(r['amount'])} on day {r['day']} of every month. "
                f"{first_run_text(r['day'])}\nManage it under More > Recurring entries.")
    if k == "add_sub":
        color = store.add_sub(f["category"], f["sub_name"])
        return (f"Sub-category <b>{esc(f['sub_name'])}</b> added under {esc(f['category'])} "
                f"with colour <code>{color}</code>.")
    if k == "add_category":
        color = store.add_category(f["c_name"], f["c_sub"], f["c_budget"])
        return (f"Category <b>{esc(f['c_name'])}</b> added (colour <code>{color}</code>) with "
                f"sub-category {esc(f['c_sub'])} and budget {money(f['c_budget'])}.")
    raise ValueError("Unknown action")


# What each form needs: writers only. Reading screens need nothing beyond viewing.
FLOW_ROLE = {k: "editor" for k in FLOWS}
FLOW_ROLE["budget"] = "editor"
