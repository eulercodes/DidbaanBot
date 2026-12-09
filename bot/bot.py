#!/usr/bin/env python3
"""Didbaan budget bot: a Telegram front end for the Didbaan Google Sheet.

The sheet is the database. Everything the bot shows is read from it live, and everything it saves
is written to it immediately (see sheets.py for how rows are placed without breaking formulas).
"""
import ctypes
import importlib.util
import sys

try:        # Low-memory server: let glibc keep one or two malloc arenas instead of one per thread.
    ctypes.CDLL("libc.so.6").mallopt(-8, 2)           # M_ARENA_MAX = 2
except Exception:
    pass

import asyncio
import csv
import io
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import ai
import charts
import config
import forecast
import helpdoc
import insights
import reports
import smsparse
import views
from sheets import LayoutError, Sheet, same_item
from util import (
    S,
    add_months,
    csv_safe,
    date_error,
    date_hint,
    esc,
    fit,
    fmt,
    money,
    next_occurrence_delta,
    norm,
    occurrence,
    parse_amount,
    parse_amount0,
    parse_date,
    parse_date_info,
    parse_day,
    parse_desc,
    parse_name,
    parse_rate,
    short_money,
    today_j,
    trunc,
    uniq,
)

log = logging.getLogger("didbaan")


def _lazy(name):
    """Import a module only when its first attribute is used. bulk.py pulls in openpyxl (~22 MB),
    which the bot needs only for /bulk, so a normal day never pays for it."""
    spec = importlib.util.find_spec(name)
    spec.loader = importlib.util.LazyLoader(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bulk = _lazy("bulk")

# ----------------------------------------------------------------------------
# Shared state: undo history and what the monthly jobs already did
# ----------------------------------------------------------------------------
STATE_LOCK = threading.Lock()
SHEET_LOCK = threading.Lock()
CHART_LOCK = threading.Lock()
STATE = {"undo": [], "debt_paid": {}, "width": {}, "bulk_undo": None, "menus": {}, "ai": {},
         "insights": {"off": [], "sent": {}}}


def load_state():
    config.DATA.mkdir(parents=True, exist_ok=True)
    try:
        s = json.loads((config.DATA / "state.json").read_text("utf-8"))
    except Exception:
        s = {}
    s.setdefault("undo", [])
    s.setdefault("debt_paid", {})
    s.setdefault("width", {})
    s.setdefault("bulk_undo", None)
    s.setdefault("menus", {})
    ins = s.setdefault("insights", {})
    ins.setdefault("off", [])
    ins.setdefault("sent", {})
    ins.pop("calls", None)                      # the daily Gemini counters moved to state["ai"] (see ai.py)
    s.setdefault("ai", {})
    s.setdefault("opening", None)               # money held before the first sheet entry (see /balance)
    return s


def width_for(uid):
    """The ruler length this person chose with /width (or the default)."""
    return STATE.get("width", {}).get(str(uid), config.MSG_WIDTH)


def save_state():
    with STATE_LOCK:
        (config.DATA / "state.json").write_text(json.dumps(STATE, ensure_ascii=False, indent=1), "utf-8")


def _locked(fn, *a, **k):
    with SHEET_LOCK:
        return fn(*a, **k)


def run(fn, *a, **k):
    """Run a blocking sheet call in a worker thread, one at a time."""
    return asyncio.to_thread(_locked, fn, *a, **k)


# ----------------------------------------------------------------------------
# Flows: every menu action is a list of steps, each asking for one thing
# ----------------------------------------------------------------------------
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
}
LABEL = {"expense": "Add expense", "income": "Add income", "debt": "Pay a debt",
         "saving": "Save to a goal", "repeat": "Repeat an entry", "bill": "Bills",
         "budget": "Edit budget", "add_debt": "Add a debt", "add_goal": "Add a goal",
         "add_bill": "Add a bill", "add_sub": "Add a sub-category", "add_category": "Add a category"}
PICK_ONLY = {"category", "sub", "debt", "goal", "bill", "bill_action", "budget_cat", "confirm"}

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
# Loading and committing (blocking, run through run())
# ----------------------------------------------------------------------------
def load_flow_data(sheet, kind, preset=None):
    f = {"kind": kind, "steps": list(FLOWS[kind]), "i": 0, "ttype": TX_KINDS.get(kind)}
    sheet.guard()
    f["cats"] = sheet.categories(force=True)
    if kind in TX_KINDS or kind == "repeat":
        f["hist"] = reports.history({"txs": sheet.tx_rows()})
    if kind in ("debt", "saving"):
        f["category"] = next((c["cat"] for c in f["cats"] if c["type"] == f["ttype"]), None)
        if f["category"] is None:
            raise ValueError(f"No '{f['ttype']}' sub-categories exist in the Categories sheet.")
    if kind == "debt":
        debts = sheet.debts()
        f["debts"] = [d for d in debts if d["current"] > 0] or debts
        if not f["debts"]:
            raise ValueError("There are no debts in the Debt Tracker.")
    if kind == "saving":
        f["goals"] = sheet.goals()
        if not f["goals"]:
            raise ValueError("There are no goals yet. Use More > Add a goal.")
    if kind == "bill":
        f["bills"] = sheet.bills()
        if not f["bills"]:
            raise ValueError("There are no bills yet. Use More > Add a bill.")
    if kind == "budget":
        f["budgets"] = sheet.budgets()
    if kind == "repeat":
        f.update(ttype=preset["type"], category=preset["cat"], sub=preset["sub"],
                 desc=S(preset["desc"]), suggest=preset["amount"])
    return f


def commit_tx(sheet, f, who):
    amount = views.signed(f)
    desc = str(f.get("desc") or "")
    row, inserted = sheet.add_transaction(f["date"], f["category"], f["sub"], desc, amount)
    rec = {"row": row, "date": f["date"], "cat": f["category"], "sub": f["sub"], "desc": desc,
           "amount": amount, "by": who, "side": None}
    extra = []
    month = f["date"][:7]
    if f["kind"] == "debt":
        d = same_item(sheet.debts(), f["debt"])
        if d:
            new = round(max(0.0, d["current"] - f["amount"]), 2)
            sheet.put("Debt Tracker", {f"C{d['row']}": new})
            rec["side"] = {"kind": "debt", "name": d["name"], "row": d["row"], "old": d["current"]}
            extra.append(f"{d['name']}: {money(d['current'])} -> {money(new)}")
            with STATE_LOCK:
                STATE["debt_paid"].setdefault(month, []).append(d["name"])
            rec["debt_paid"] = [month, d["name"]]
    elif f["kind"] == "saving":
        g = same_item(sheet.goals(), f["goal"])
        if g:
            new = round(g["current"] + f["amount"], 2)
            sheet.put("Goals", {f"C{g['row']}": new})
            rec["side"] = {"kind": "goal", "name": g["name"], "row": g["row"], "old": g["current"]}
            extra.append(f"{g['name']}: {money(g['current'])} -> {money(new)} of {money(g['target'])}")
    with STATE_LOCK:
        STATE["undo"].append(rec)
        STATE["undo"] = STATE["undo"][-30:]
    save_state()
    alert = None
    if f["ttype"] == "Expense":
        alert = reports.alerts_for(sheet.snapshot(light=True), month, f["category"])
    return views.receipt_html(f, desc, amount, row, inserted, extra, alert)


def commit_flow(sheet, f, who):
    k = f["kind"]
    if k in TX_KINDS or k == "repeat":
        return commit_tx(sheet, f, who)
    if k == "bill":
        sheet.mark_bill(f["bill"]["row"], True)
        out = f"<b>{esc(f['bill']['name'])}</b> marked as paid."
        if f.get("log"):
            out += "\n\n" + commit_tx(sheet, f, who)
        return out
    if k == "budget":
        b = f["budget"]
        was_formula = sheet.budget_is_formula(b["row"])
        sheet.set_budget(b["row"], b["cat"], f["budget_amount"])
        out = f"Budget for <b>{esc(b['cat'])}</b> is now {money(f['budget_amount'])} per month."
        if was_formula:
            out += ("\n<i>It was calculated by the sheet (the Debt Tracker's min. payments); it is a fixed amount "
                    "now. Put the formula back in the cell to make it follow the Debt Tracker again.</i>")
        return out
    if k == "add_debt":
        sheet.add_debt(f["d_name"], f["d_original"], f["d_current"], f["d_min"], f["d_rate"], f["d_due"])
        return f"Debt <b>{esc(f['d_name'])}</b> added. Totals and the debt chart now include it."
    if k == "add_goal":
        sheet.add_goal(f["g_name"], f["g_target"], f["g_current"], f["g_date"])
        return f"Goal <b>{esc(f['g_name'])}</b> added. The goals chart now includes it."
    if k == "add_bill":
        sheet.add_bill(f["b_name"], f["b_due"], f["b_amount"])
        return f"Bill <b>{esc(f['b_name'])}</b> added to the Dashboard table."
    if k == "add_sub":
        color = sheet.add_sub(f["category"], f["sub_name"])
        return (f"Sub-category <b>{esc(f['sub_name'])}</b> added under {esc(f['category'])} "
                f"with colour <code>{color}</code>.")
    if k == "add_category":
        color = sheet.add_category(f["c_name"], f["c_sub"], f["c_budget"])
        return (f"Category <b>{esc(f['c_name'])}</b> added (colour <code>{color}</code>) with "
                f"sub-category {esc(f['c_sub'])} and budget {money(f['c_budget'])}. It now appears in "
                "Categories, Budget Setup, the dashboard table and its charts.")
    raise ValueError("Unknown action")


# ----------------------------------------------------------------------------
# Telegram plumbing: one "panel" message per person is edited in place
# ----------------------------------------------------------------------------
MENU = [
    [("Add expense", "act:expense", "danger"), ("Add income", "act:income", "success")],
    [("Pay a debt", "act:debt"), ("Save to a goal", "act:saving")],
    [("Bills", "act:bill"), ("Repeat an entry", "act:repeat")],
    [("Dashboard", "act:dashboard", "primary"), ("This month", "act:summary")],
    [("Insights", "act:insights", "primary"), ("Forecast", "act:forecast", "primary")],
    [("History", "act:recent"), ("Debts and goals", "act:debts")],
    [("More", "more"), ("Help", "help")],
]
MORE = [
    [("Add a debt", "act:add_debt"), ("Add a goal", "act:add_goal")],
    [("Add a bill", "act:add_bill"), ("Add a sub-category", "act:add_sub")],
    [("Add a category", "act:add_category"), ("Edit budget", "act:budget")],
    [("Undo last entry", "act:undo"), ("Search entries", "act:find")],
    [("Message width", "act:width")],
    [("Back to menu", "menu")],
]


def btn(item):
    """(text, callback_data[, style]) -> button. style is 'primary' (blue), 'success' (green) or
    'danger' (red); Telegram clients from February 2026 show it, older ones show a plain button."""
    text, data, *rest = item
    return InlineKeyboardButton(text, callback_data=data, **({"style": rest[0]} if rest and rest[0] else {}))


def markup(rows):
    return InlineKeyboardMarkup([[btn(i) for i in row] for row in rows])


OPT_STYLE = {("save",): "success", ("date", "today"): "primary"}


def flow_markup(opts, back):
    buttons = [btn((label, f"pick:{i}", OPT_STYLE.get(v))) for i, (label, v) in enumerate(opts)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    nav = [btn(("Back", "back"))] if back else []
    nav.append(btn(("Cancel", "cancel", "danger")))
    return InlineKeyboardMarkup(rows + [nav])


def help_markup(key=None):
    """Topic list, or Previous / Next / All topics under a topic page."""
    if key is None:
        keys = helpdoc.KEY_ORDER
        rows = [[(helpdoc.TITLES[k], f"help:{k}") for k in keys[i:i + 2]] for i in range(0, len(keys), 2)]
        return markup(rows + [[("Menu", "menu")]])
    prev, nxt = helpdoc.neighbours(key)
    nav = []
    if prev:
        nav.append((trunc("Previous: " + helpdoc.TITLES[prev], 30), f"help:{prev}"))
    if nxt:
        nav.append((trunc("Next: " + helpdoc.TITLES[nxt], 30), f"help:{nxt}", "primary"))
    return markup(([nav] if nav else []) + [[("All topics", "help"), ("Menu", "menu")]])


def strip_tags(text):
    return re.sub(r"<[^>]+>", "", text).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


async def strip_keyboard(ctx, chat, message_id):
    try:
        await ctx.bot.edit_message_reply_markup(chat, message_id, reply_markup=None)
    except Exception:
        pass


def track_menu(uid, message_id, menu):
    """Remember the message that currently shows the main menu, so it can refresh itself at midnight.
    Showing anything else in that same message (a question, a report ...) forgets it again."""
    key = str(uid)
    with STATE_LOCK:
        menus = STATE.setdefault("menus", {})
        if menu:
            menus[key] = {"id": message_id, "date": fmt(today_j())}
            changed = True
        elif menus.get(key, {}).get("id") == message_id:
            del menus[key]
            changed = True
        else:
            changed = False
    if changed:
        save_state()


async def show(ctx, chat, text, reply_markup=None, new=False, menu=False):
    """Edit the person's panel message in place; send a new one when that is not possible.
    `menu=True` marks the message as the live main menu (see track_menu)."""
    new = ctx.user_data.pop("force_new", False) or new     # typed /commands never rewrite old messages
    width = width_for(chat)
    text = fit(text, width)
    panel = ctx.user_data.get("panel")
    if panel and not new:
        try:
            await ctx.bot.edit_message_text(text, chat_id=chat, message_id=panel,
                                            parse_mode=ParseMode.HTML, reply_markup=reply_markup)
            track_menu(chat, panel, menu)
            return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                track_menu(chat, panel, menu)
                return
            log.info("edit failed (%s), sending a new message", e)
    if panel and new:
        await strip_keyboard(ctx, chat, panel)
    try:
        m = await ctx.bot.send_message(chat, text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    except BadRequest as e:
        log.warning("HTML rejected (%s), sending plain text", e)
        m = await ctx.bot.send_message(chat, fit(strip_tags(text.rstrip("\u2800").rstrip()), width),
                                       reply_markup=reply_markup)
    ctx.user_data["panel"] = m.message_id
    track_menu(chat, m.message_id, menu)


def build_status(sheet):
    """The menu card: month at a glance, headed by today's date."""
    snap = sheet.snapshot(light=True)
    today = today_j()
    month = fmt(today)[:7]
    return views.status_html(today, reports.month_summary(snap, month), reports.safe_to_spend(snap, today))


async def get_status(ctx):
    cache = ctx.application.bot_data.get("status")
    now = asyncio.get_running_loop().time()
    if cache and now - cache[0] < 45:
        return cache[1]
    sheet = ctx.application.bot_data["sheet"]
    try:
        text = await run(build_status, sheet)
    except Exception:
        log.exception("status failed")
        return "<b>Didbaan</b>"
    ctx.application.bot_data["status"] = (now, text)
    return text


async def show_menu(ctx, chat, note=None, new=False):
    text = await get_status(ctx)
    if note:
        text = f"{note}\n\n{text}"
    await show(ctx, chat, text, markup(MENU), new=new, menu=True)


async def ask(ctx, chat):
    f = ctx.user_data["flow"]
    while is_auto(f["steps"][f["i"]], f):
        step = f["steps"][f["i"]]
        apply_pick(step, f, options_for(step, f)[0][1])
        f["i"] += 1
    step = f["steps"][f["i"]]
    opts = options_for(step, f)
    if step in PICK_ONLY and not opts:
        ctx.user_data.pop("flow", None)
        await show_menu(ctx, chat, "There is nothing to choose from here. Check the Categories sheet.")
        return
    f["opts"] = opts
    await show(ctx, chat, prompt_html(step, f), flow_markup(opts, f["i"] > 0))


async def begin(ctx, chat, kind, preset=None):
    sheet = ctx.application.bot_data["sheet"]
    try:
        f = await run(load_flow_data, sheet, kind, preset)
    except Exception as e:
        log.exception("flow start failed")
        await show_menu(ctx, chat, esc(f"Could not start: {e}"))
        return
    f["cal"] = ctx.user_data.get("cal", "j")      # which calendar short date forms mean
    ctx.user_data["flow"] = f
    await ask(ctx, chat)


async def finish(ctx, chat, who):
    f = ctx.user_data.pop("flow")
    sheet = ctx.application.bot_data["sheet"]
    try:
        msg = await run(commit_flow, sheet, f, who)
    except Exception as e:
        log.exception("commit failed")
        msg = esc(f"Could not save: {e}")
    ctx.application.bot_data["status"] = None
    await show(ctx, chat, msg)           # the panel becomes the receipt and stays in the chat
    ctx.user_data["panel"] = None
    if await next_sms(ctx, chat):        # more bank messages waiting: open the next one
        return
    await show_menu(ctx, chat)


async def process(ctx, chat, who, value, is_pick):
    f = ctx.user_data["flow"]
    step = f["steps"][f["i"]]
    err = apply_pick(step, f, value) if is_pick else apply_text(step, f, value)
    if err == "__stay__":                # the calendar switch: remember it and ask again
        ctx.user_data["cal"] = f.get("cal", "j")
        await ask(ctx, chat)
        return
    if err:
        err = date_error(f.get("cal", "j")) if err == "__date__" else err
        await show(ctx, chat, esc(err) + "\n\n" + prompt_html(step, f), flow_markup(f["opts"], f["i"] > 0))
        return
    if step == "confirm":
        await finish(ctx, chat, who)
        return
    f["i"] += 1
    skip_filled(f)
    await ask(ctx, chat)


def authorized(fn):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        u = update.effective_user
        if u is None or u.id not in config.ALLOWED:
            if update.callback_query:
                await update.callback_query.answer()
            if update.effective_message:
                await update.effective_message.reply_text(
                    f"Not authorized. Your Telegram id is {u.id if u else 'unknown'}.")
            return
        is_command = (update.callback_query is None and update.message is not None
                      and (update.message.text or "").startswith("/"))
        if is_command:                     # a typed command: answer in a NEW message, drop any open flow
            ctx.user_data["force_new"] = True
            ctx.user_data.pop("flow", None)
            ctx.user_data.pop("await_find", None)
            ctx.user_data.pop("bulk", None)
            ctx.user_data.pop("sms_queue", None)
            ctx.user_data.pop("sms_batch", None)
        else:
            ctx.user_data.pop("force_new", None)
        try:
            return await fn(update, ctx)
        except LayoutError as e:
            await show_menu(ctx, update.effective_chat.id, esc(str(e)))
        except Exception:
            log.exception("handler failed")
            try:
                await show_menu(ctx, update.effective_chat.id, "Something went wrong. It was logged.")
            except Exception:
                log.exception("could not even show the menu")
    return wrapper


# ----------------------------------------------------------------------------
# Screens
# ----------------------------------------------------------------------------
def dash_markup(month):
    return markup([
        [("Spending", f"dash:spending:{month}"), ("Budget", f"dash:budget:{month}")],
        [("Trend", f"dash:trend:{month}"), ("Pace", f"dash:pace:{month}")],
        [("Debts", f"dash:debts:{month}"), ("Goals", f"dash:goals:{month}")],
        [("Previous month", f"dash:all:{add_months(month, -1)}"),
         ("Next month", f"dash:all:{add_months(month, 1)}")],
        [("Menu", "menu:new", "primary")]])


async def send_chart(ctx, chat, kind, month, old_msg=None):
    sheet = ctx.application.bot_data["sheet"]
    snap = await run(sheet.snapshot)
    today = today_j()
    s = reports.month_summary(snap, month)
    safe = reports.safe_to_spend(snap, today) if month == fmt(today)[:7] else None
    caption = views.summary_html(s, safe)
    if len(caption) > 1000:
        caption = caption[:990] + "</pre>"
    if old_msg:
        await strip_keyboard(ctx, chat, old_msg)
    if not charts.AVAILABLE:
        await ctx.bot.send_message(chat, caption, parse_mode=ParseMode.HTML, reply_markup=dash_markup(month))
        return

    def render():
        with CHART_LOCK:
            return charts.dashboard(snap, month) if kind == "all" else charts.single(kind, snap, month)
    png = await asyncio.to_thread(render)
    try:
        await ctx.bot.send_photo(chat, png, caption=caption, parse_mode=ParseMode.HTML,
                                 reply_markup=dash_markup(month))
    except BadRequest:
        await ctx.bot.send_photo(chat, png, caption=strip_tags(caption)[:1000],
                                 reply_markup=dash_markup(month))


async def send_summary(ctx, chat, month):
    sheet = ctx.application.bot_data["sheet"]
    snap = await run(sheet.snapshot, True)
    today = today_j()
    safe = reports.safe_to_spend(snap, today) if month == fmt(today)[:7] else None
    await show(ctx, chat, views.summary_html(reports.month_summary(snap, month), safe), markup(MENU))


async def show_debts_goals(ctx, chat):
    snap = await run(ctx.application.bot_data["sheet"].snapshot)
    month = fmt(today_j())[:7]
    await show(ctx, chat, views.debts_goals_html(snap),
               markup([[("Debt chart", f"dash:debts:{month}"), ("Goal chart", f"dash:goals:{month}")],
                       [("Menu", "menu")]]))


HISTORY_SIZE = 10


async def show_recent(ctx, chat, page=0):
    """The transaction history: newest first, HISTORY_SIZE per page, with Newer / Older buttons."""
    snap = await run(ctx.application.bot_data["sheet"].snapshot, True)
    txs, total, page, pages = reports.history_page(snap, page, HISTORY_SIZE)
    start = page * HISTORY_SIZE
    ctx.user_data["recent"] = txs                      # the entries on screen, for the Delete buttons
    ctx.user_data["hist_page"] = page
    nav = []
    if page > 0:
        nav.append((f"Newer {HISTORY_SIZE}", f"hist:{page - 1}"))
    if page < pages - 1:
        nav.append((f"Older {HISTORY_SIZE}", f"hist:{page + 1}", "primary"))
    buttons = [(f"Del {start + i + 1}", f"rdel:{i}") for i in range(len(txs))]
    rows = ([nav] if nav else []) + [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    last = [("Search", "act:find"), ("Menu", "menu")]
    rows.append(([("Newest", "hist:0")] if page >= 2 else []) + last)
    await show(ctx, chat, views.history_html(txs, start, total, page, pages)
               + "\n<i>Newest first. Delete only clears the entry.</i>", markup(rows))


async def show_repeat(ctx, chat):
    snap = await run(ctx.application.bot_data["sheet"].snapshot, True)
    combos = reports.recent_combos(snap, 8)
    ctx.user_data["combos"] = combos
    if not combos:
        await show_menu(ctx, chat, "There are no entries to repeat yet.")
        return
    rows = [[(trunc(f"{c['sub']}: {c['desc'] or '-'} ({short_money(c['amount'])})", 40), f"rec:{i}")]
            for i, c in enumerate(combos)] + [[("Menu", "menu")]]
    await show(ctx, chat, "<b>Repeat an entry</b>\nPick one; I will ask only for the amount and date.",
               markup(rows))


async def offer_undo(ctx, chat):
    with STATE_LOCK:
        rec = STATE["undo"][-1] if STATE["undo"] else None
    if not rec:
        await show_menu(ctx, chat, "Nothing to undo.")
        return
    await show(ctx, chat,
               f"<b>Undo the last entry?</b>\n<blockquote>{esc(rec['date'])}  {esc(rec['cat'])} / {esc(rec['sub'])}\n"
               f"{esc(rec['desc']) or '-'}\n<b>{money(rec['amount'])}</b>  (added by {esc(rec['by'])})</blockquote>\n"
               "<i>The row keeps its Date, Month and Type; the rest is cleared and balances are restored.</i>",
               markup([[("Undo it", "undo_yes", "danger"), ("Keep it", "menu")]]))


async def do_undo(ctx, chat):
    sheet = ctx.application.bot_data["sheet"]
    with STATE_LOCK:
        rec = STATE["undo"][-1] if STATE["undo"] else None
    if not rec:
        await show_menu(ctx, chat, "Nothing to undo.")
        return
    try:
        def work():
            sheet.clear_tx(rec)
            sheet.restore_side(rec.get("side"))
        await run(work)
    except Exception as e:
        await show_menu(ctx, chat, esc(f"Could not undo: {e}"))
        return
    with STATE_LOCK:
        STATE["undo"].pop()
        if rec.get("debt_paid"):
            m, name = rec["debt_paid"]
            if name in STATE["debt_paid"].get(m, []):
                STATE["debt_paid"][m].remove(name)
    save_state()
    ctx.application.bot_data["status"] = None
    await show_menu(ctx, chat, "Undone.")


# ----------------------------------------------------------------------------
# Handlers
# ----------------------------------------------------------------------------
@authorized
async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data, chat = q.data, q.message.chat_id
    who = update.effective_user.first_name or "someone"
    ctx.user_data.pop("await_find", None)
    if not data.startswith("bk:"):
        ctx.user_data.pop("bulk", None)            # leaving the bulk screens abandons the update
    if q.message.text:                       # interact with the message the person tapped
        ctx.user_data["panel"] = q.message.message_id

    if data in ("menu", "menu:new", "cancel"):
        ctx.user_data.pop("sms_queue", None)       # leaving a batch of bank messages drops the rest
        ctx.user_data.pop("sms_batch", None)
    if data == "menu":
        ctx.user_data.pop("flow", None)
        await show_menu(ctx, chat)
    elif data == "menu:new":
        ctx.user_data.pop("flow", None)
        await strip_keyboard(ctx, chat, q.message.message_id)
        ctx.user_data["panel"] = None
        await show_menu(ctx, chat, new=True)
    elif data == "more":
        await show(ctx, chat, "<b>More</b>", markup(MORE))
    elif data == "help":
        await show(ctx, chat, helpdoc.index_html(), help_markup())
    elif data.startswith("help:") and data[5:] in helpdoc.BUILDERS:
        await show(ctx, chat, helpdoc.topic_html(data[5:]), help_markup(data[5:]))
    elif data == "cancel":
        ctx.user_data.pop("flow", None)
        await show_menu(ctx, chat, "Cancelled.")
    elif data == "act:summary":
        await send_summary(ctx, chat, fmt(today_j())[:7])
    elif data == "act:dashboard":
        await send_chart(ctx, chat, "all", fmt(today_j())[:7])
    elif data == "act:debts":
        await show_debts_goals(ctx, chat)
    elif data == "act:recent":
        await show_recent(ctx, chat)
    elif data.startswith("hist:"):
        await show_recent(ctx, chat, int(data[5:]))
    elif data == "act:insights":
        await show_insights_panel(ctx, chat)
    elif data == "ins:privacy":
        await show(ctx, chat, INSIGHT_PRIVACY[config.INSIGHTS_DETAIL], markup([[("Back", "act:insights"), ("Menu", "menu")]]))
    elif data in ("ins:week", "ins:month", "ins:all"):
        await send_insight(ctx, chat, data[4:])
    elif data == "act:forecast":
        await send_forecast(ctx, chat, "all")
    elif data == "fc:ai":
        await send_forecast_note(ctx, chat, old_msg=q.message.message_id)
    elif data.startswith("fc:") and data[3:] in ("all", *charts.FC_ORDER):
        await send_forecast(ctx, chat, data[3:], old_msg=q.message.message_id)
    elif data.startswith("sms:"):
        await handle_sms_action(ctx, chat, data[4:], who)
    elif data == "act:repeat":
        await show_repeat(ctx, chat)
    elif data == "act:undo":
        await offer_undo(ctx, chat)
    elif data == "act:width":
        await show_width(ctx, chat, update.effective_user.id)
    elif data.startswith("wd:"):
        _, kind, value = data.split(":")
        uid = update.effective_user.id
        set_width(uid, int(value) if kind == "s" else width_for(uid) + int(value))
        await show_width(ctx, chat, uid)
    elif data == "act:find":
        ctx.user_data["await_find"] = True
        await show(ctx, chat, "<b><u>Search entries</u></b>\nType what to look for. Every word must match "
                              "the category, sub-category, description or date; a number also matches an "
                              "amount. Add a month to limit it, for example <code>coffee 1405-07</code>.",
                   markup([[("Cancel", "menu", "danger")]]))
    elif data == "fd:top":
        await show_find(ctx, chat, "top", 0)
    elif data == "fd:sum":
        await show_find(ctx, chat, "sum")
    elif data.startswith("fd:p:"):
        await show_find(ctx, chat, "page", int(data[5:]))
    elif data == "fd:sort":
        st = ctx.user_data.get("find")
        if st:
            st["sort"] = SORT_NEXT[st["sort"]]
            st["page"] = 0
        await show_find(ctx, chat)
    elif data == "fd:csv":
        await send_find_csv(ctx, chat)
    elif data == "undo_yes":
        await do_undo(ctx, chat)
    elif data.startswith("dash:"):
        _, kind, month = data.split(":", 2)
        await send_chart(ctx, chat, kind, month, old_msg=q.message.message_id)
    elif data.startswith("rec:"):
        combos = ctx.user_data.get("combos", [])
        idx = int(data[4:])
        if idx < len(combos):
            await begin(ctx, chat, "repeat", combos[idx])
    elif data.startswith("rdel:"):
        t = ctx.user_data.get("recent", [])[int(data[5:])]
        warn = ("\n<i>This was a debt or savings entry. Balances are not changed by deleting.</i>"
                if t["type"] in ("Debt", "Savings") else "")
        await show(ctx, chat, f"<b>Delete this entry?</b>\n{views.entries_html([t], 'Entry')}{warn}",
                   markup([[("Delete", "rdel_yes:" + data[5:], "danger"), ("Keep", f"hist:{ctx.user_data.get('hist_page', 0)}")]]))
    elif data.startswith("rdel_yes:"):
        t = ctx.user_data.get("recent", [])[int(data[9:])]
        await run(ctx.application.bot_data["sheet"].clear_tx, t)
        ctx.application.bot_data["status"] = None
        await show_recent(ctx, chat, ctx.user_data.get("hist_page", 0))
    elif data == "check_fix":
        issues = await run(ctx.application.bot_data["sheet"].check_integrity, True)
        await show_menu(ctx, chat, "<b>Repaired</b>\n" + esc("\n".join(issues) or "Nothing needed repairing."))
    elif data == "fixtypes_yes":
        n = await run(ctx.application.bot_data["sheet"].fix_types)
        await show_menu(ctx, chat, f"Restored the Type formula on {n} rows.")
    elif data.startswith("bk:"):
        await handle_bulk(ctx, chat, data)
    elif data.startswith("act:"):
        ctx.user_data.pop("flow", None)
        await begin(ctx, chat, data[4:])
    elif data == "back" and "flow" in ctx.user_data:
        go_back(ctx.user_data["flow"])
        await ask(ctx, chat)
    elif data.startswith("pick:") and "flow" in ctx.user_data:
        f = ctx.user_data["flow"]
        idx = int(data[5:])
        if idx < len(f.get("opts", [])):
            await process(ctx, chat, who, f["opts"][idx][1], True)
    else:
        await show_menu(ctx, chat, "That button is no longer active.")


@authorized
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    b = ctx.user_data.get("bulk")
    if b and b.get("stage") == "await_file":                # rows pasted as a message
        await bulk_from_text(ctx, chat, b, update.message.text, "Pasted message", update.message)
        return
    if b and b.get("stage") in ("keys", "preview"):
        try:
            await update.message.delete()
        except Exception:
            pass
        note = ("Send the .xlsx file here, or tap Cancel." if b["stage"] == "await_file"
                else "Use the buttons below, or tap Cancel.")
        await show(ctx, chat, f"<i>A bulk update is open. {note}</i>\n\n" + (
            bulk.intro_html(b["table"]) if b["stage"] == "await_file" else
            bulk.keys_html(b) if b["stage"] == "keys" else bulk.preview_html(b)),
            {"await_file": markup([[("Download current data (xlsx)", "bk:export", "primary")],
                                   [("Other section", "bk:sections"), ("Cancel", "menu", "danger")]]),
             "keys": bulk_keys_markup(b) if b["stage"] == "keys" else None}.get(b["stage"])
            or markup([[("Change key", "bk:keys"), ("Cancel", "menu", "danger")]]))
        return
    if ctx.user_data.pop("await_find", False):          # the answer to "what to search for"
        try:
            await update.message.delete()
        except Exception:
            pass
        await start_find(ctx, chat, update.message.text)
        return
    f = ctx.user_data.get("flow")
    if not f:
        if smsparse.looks_like_sms(update.message.text):    # a bank SMS or notification pasted or forwarded
            await handle_sms(ctx, chat, update.message.text, update.effective_user.first_name or "someone",
                             update.message)
            return
        await show_menu(ctx, chat, "Use the menu below.", new=True)
        return
    step = f["steps"][f["i"]]
    if step in PICK_ONLY:
        await show(ctx, chat, "Please use the buttons.\n\n" + prompt_html(step, f),
                   flow_markup(f["opts"], f["i"] > 0))
    else:
        text = update.message.text
        try:
            await update.message.delete()    # keep the chat clean; the panel shows the answer
        except Exception:
            pass
        await process(ctx, chat, update.effective_user.first_name or "someone", text, False)


@authorized
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("flow", None)
    await show_menu(ctx, update.effective_chat.id, new=True)


@authorized
async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("flow", None)
    await show_menu(ctx, update.effective_chat.id, "Cancelled.", new=True)


def month_arg(args):
    month = fmt(today_j())[:7]
    if args and re.fullmatch(r"\d{4}-\d{1,2}", norm(args[0])) and int(norm(args[0])[:4]) < 1700:
        d = parse_date(norm(args[0]) + "-01")
        month = d[:7] if d else month
    return month


@authorized
async def cmd_summary(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await send_summary(ctx, update.effective_chat.id, month_arg(ctx.args))


@authorized
async def cmd_dashboard(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await send_chart(ctx, update.effective_chat.id, "all", month_arg(ctx.args))


@authorized
async def cmd_debts(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await show_debts_goals(ctx, update.effective_chat.id)


@authorized
async def cmd_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await show_recent(ctx, update.effective_chat.id)


@authorized
async def cmd_undo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await offer_undo(ctx, update.effective_chat.id)


WIDTH_PRESETS = [("Compact", 20), ("Standard", 28), ("Wide", 36), ("Maximum", 44)]


async def show_width(ctx, chat, uid):
    w = width_for(uid)
    state = f"a ruler of <b>{w}</b>" if w else "<b>no ruler</b> (off)"
    rows = [[("Narrower", "wd:d:-2"), ("Wider", "wd:d:2", "primary")],
            [(f"{n} ({v})", f"wd:s:{v}") for n, v in WIDTH_PRESETS[:2]],
            [(f"{n} ({v})", f"wd:s:{v}") for n, v in WIDTH_PRESETS[2:]],
            [("Off", "wd:s:0"), ("Done", "menu", "success")]]
    await show(ctx, chat, "<b><u>Message width</u></b>\nEvery message ends with an invisible ruler line so all "
                          f"the bubbles are the same width. This one is using {state}.\n"
                          "<blockquote>Tap Wider until the bubble stops getting wider, or a blank line appears "
                          "under this text. Then tap Narrower once.</blockquote>\n"
                          "<i>Phone and computer need different values. This is saved for you only.</i>",
               markup(rows))


def set_width(uid, value):
    with STATE_LOCK:
        STATE.setdefault("width", {})[str(uid)] = max(0, min(80, int(value)))
    save_state()


# ----------------------------------------------------------------------------
# /bulk: update a whole section of the sheet from an uploaded .xlsx file.
# It is deliberately reachable only by typing the command: no menu or help button opens it.
# ----------------------------------------------------------------------------
def bulk_sections_markup():
    rows, row = [], []
    for k in bulk.ORDER:
        row.append((bulk.SECTIONS[k]["label"], f"bk:sec:{k}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    return markup(rows + ([row] if row else []) + [[("Cancel", "menu", "danger")]])


BULK_INTRO = ("<b><u>Bulk update</u></b>\nUpdate a whole part of the sheet from an Excel file.\n"
              "<blockquote>1. Pick the part of the sheet\n2. Send an .xlsx, .txt or .csv file, or paste the rows, with the header row matching exactly\n"
              "3. Choose which columns identify a row\n4. Check the preview, then apply\n"
              "A backup of the current data is sent first, and the update can be undone.</blockquote>\n"
              "Which part do you want to update?")


def bulk_keys_markup(b):
    t, keys = b["table"], b["keys"]
    items = []
    for i, h in enumerate(t["headers"]):
        on = h in keys
        items.append((("Key: " if on else "") + h + (" (formula)" if h in t["computed"] else ""),
                      f"bk:t:{i}", "success" if on else None))
    on = bulk.POSITION in keys
    items.append((("Key: " if on else "") + "Row position", "bk:rn", "success" if on else None))
    rows = [items[i:i + 2] for i in range(0, len(items), 2)]
    if b["key"] in ("transactions", "budget"):
        rows.append([("Unknown categories: " + ("allowed" if b.get("lenient") else "not allowed"), "bk:len",
                      "danger" if b.get("lenient") else None)])
    return markup(rows + [[("Continue", "bk:go", "primary"), ("Cancel", "menu", "danger")]])


async def show_bulk_keys(ctx, chat):
    b = ctx.user_data["bulk"]
    b["stage"] = "keys"
    await show(ctx, chat, bulk.keys_html(b), bulk_keys_markup(b))


async def make_bulk_plan(ctx, chat):
    b = ctx.user_data["bulk"]
    sheet = ctx.application.bot_data["sheet"]
    kcols = [k for k in b["keys"] if k != bulk.POSITION]
    if not b["keys"]:
        await show(ctx, chat, "Pick at least one column that identifies a row.\n\n" + bulk.keys_html(b),
                   bulk_keys_markup(b))
        return

    def work():
        table = bulk.read_table(sheet, b["key"])
        missing = [h for h in table["headers"] if h not in b["table"]["headers"]]
        if missing or table["headers"] != b["table"]["headers"]:
            raise LayoutError("The headers in the sheet changed while you were working. Please start again with /bulk.")
        return table, bulk.build_plan(table, b["upload"], b["keys"], bulk.build_ctx(sheet), b.get("lenient"))

    b["table"], b["plan"] = await run(work)
    if not [h for h in b["table"]["headers"] if h not in kcols and h not in b["table"]["computed"]]:
        await show(ctx, chat, "Every column is a key or a formula, so there is nothing left to update. "
                              "Turn some keys off.\n\n" + bulk.keys_html(b), bulk_keys_markup(b))
        return
    b["stage"] = "preview"
    n = len(b["plan"]["cells"])
    rows = ([[(f"Apply {n} changes", "bk:apply", "success")]] if n else []) + \
        [[("Change key", "bk:keys"), ("Report (CSV)", "bk:report")], [("Cancel", "menu", "danger")]]
    await show(ctx, chat, bulk.preview_html(b), markup(rows))


async def send_bulk_csv(ctx, chat, rows, filename, caption):
    buf = io.StringIO()
    csv.writer(buf).writerows([[csv_safe(c) for c in row] for row in rows])
    await ctx.bot.send_document(chat, document=io.BytesIO(("\ufeff" + buf.getvalue()).encode("utf-8")),
                                filename=filename, caption=caption)


async def handle_bulk(ctx, chat, data):
    sheet = ctx.application.bot_data["sheet"]
    parts = data.split(":")
    act = parts[1]
    if act == "undo":
        await offer_bulk_undo(ctx, chat)
        return
    if act == "undo_yes":
        await do_bulk_undo(ctx, chat)
        return
    b = ctx.user_data.get("bulk")
    if not b:
        await show_menu(ctx, chat, "That bulk update is no longer active. Send /bulk to start again.")
        return
    if act in ("t", "rn", "len", "keys", "go", "report", "apply") and "upload" not in b:
        await show_menu(ctx, chat, "That bulk update is no longer active. Send /bulk to start again.")
        return
    if act == "sections":
        b.clear()
        b["stage"] = "section"
        await show(ctx, chat, BULK_INTRO, bulk_sections_markup())
    elif act == "sec":
        key = parts[2]
        await run(sheet.guard)
        b.clear()
        b.update(stage="await_file", key=key, table=await run(bulk.read_table, sheet, key))
        await show(ctx, chat, bulk.intro_html(b["table"]),
                   markup([[("Download current data (xlsx)", "bk:export", "primary")],
                           [("Other section", "bk:sections"), ("Cancel", "menu", "danger")]]))
    elif act == "export":
        table = await run(bulk.read_table, sheet, b["key"])
        await ctx.bot.send_document(chat, document=io.BytesIO(bulk.export_xlsx(table)),
                                    filename=f"didbaan_{b['key']}.xlsx",
                                    caption="Current data. Edit it, keep the header row, and send it back here.")
    elif act == "t":
        h = b["table"]["headers"][int(parts[2])]
        b["keys"] = [k for k in b["keys"] if k != h] if h in b["keys"] else b["keys"] + [h]
        await show_bulk_keys(ctx, chat)
    elif act == "rn":
        b["keys"] = [k for k in b["keys"] if k != bulk.POSITION] if bulk.POSITION in b["keys"] \
            else b["keys"] + [bulk.POSITION]
        await show_bulk_keys(ctx, chat)
    elif act == "len":
        b["lenient"] = not b.get("lenient")
        await show_bulk_keys(ctx, chat)
    elif act == "keys":
        await show_bulk_keys(ctx, chat)
    elif act == "go":
        await make_bulk_plan(ctx, chat)
    elif act == "report" and b.get("plan"):
        await send_bulk_csv(ctx, chat, bulk.report_rows(b["plan"]), f"didbaan_{b['key']}_report.csv",
                            "Every change, and every row that was skipped, with the reason.")
    elif act == "apply" and b.get("plan") and b.get("stage") == "preview":
        await apply_bulk(ctx, chat)


async def apply_bulk(ctx, chat):
    b = ctx.user_data["bulk"]
    sheet = ctx.application.bot_data["sheet"]
    b["stage"] = "applying"                                       # ignore a second tap
    try:
        await run(bulk.verify, sheet, b["table"], b["plan"])
    except bulk.StaleError as e:
        ctx.user_data.pop("bulk", None)
        await show_menu(ctx, chat, esc(f"Nothing was written. {e} Send /bulk to start again."))
        return
    stamp = datetime.now(config.TZ).strftime("%Y%m%d_%H%M")
    await ctx.bot.send_document(chat, document=io.BytesIO(bulk.export_xlsx(b["table"])),
                                filename=f"backup_{b['key']}_{stamp}.xlsx",
                                caption=f"Backup of {bulk.SECTIONS[b['key']]['label']} before the update.")
    try:
        rec = await run(bulk.apply_plan, sheet, b["table"], b["plan"])
    except bulk.PartialError as e:
        log.exception("bulk apply stopped part-way")
        with STATE_LOCK:
            STATE["bulk_undo"] = e.rec if e.rec["cells"] else None
        save_state()
        ctx.user_data.pop("bulk", None)
        await show_menu(ctx, chat, esc(f"The update stopped part-way: {e.written} of {e.total} cells were written "
                                       f"before an error ({e}). Send /bulk undo to put them back, or use the backup above."))
        return
    except Exception as e:
        log.exception("bulk apply failed")
        ctx.user_data.pop("bulk", None)
        await show_menu(ctx, chat, esc(f"The update stopped: {e}. Please check the sheet; the backup above has the old data."))
        return
    with STATE_LOCK:
        STATE["bulk_undo"] = rec if rec["cells"] else None
    save_state()
    plan = b["plan"]
    ctx.user_data.pop("bulk", None)
    ctx.application.bot_data["status"] = None
    await show(ctx, chat, bulk.result_html(rec, plan),
               markup([[("Undo this update", "bk:undo", "danger"), ("Menu", "menu")]]))


async def offer_bulk_undo(ctx, chat):
    rec = STATE.get("bulk_undo")
    if not rec or not rec.get("cells"):
        await show_menu(ctx, chat, "There is no bulk update to undo.")
        return
    await show(ctx, chat, f"<b><u>Undo the last bulk update?</u></b>\n<blockquote>{esc(rec['label'])}, "
                          f"{len(rec['cells'])} cells in {rec['rows']} rows, {esc(rec['when'])}</blockquote>\n"
                          "<i>Only cells that still hold what the update wrote are put back; anything you edited "
                          "since is left alone and counted.</i>",
               markup([[("Undo it", "bk:undo_yes", "danger"), ("Keep it", "menu")]]))


async def do_bulk_undo(ctx, chat):
    rec = STATE.get("bulk_undo")
    if not rec or not rec.get("cells"):
        await show_menu(ctx, chat, "There is no bulk update to undo.")
        return
    restored, skipped = await run(bulk.undo_apply, ctx.application.bot_data["sheet"], rec)
    with STATE_LOCK:
        STATE["bulk_undo"] = None
    save_state()
    ctx.application.bot_data["status"] = None
    await show_menu(ctx, chat, f"Bulk update undone: {restored} cells restored"
                               + (f", {skipped} left alone because they changed since." if skipped else "."))


@authorized
async def cmd_bulk(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """/bulk starts it; /bulk undo takes back the last one."""
    chat = update.effective_chat.id
    if ctx.args and ctx.args[0].lower() == "undo":
        await offer_bulk_undo(ctx, chat)
        return
    ctx.user_data["bulk"] = {"stage": "section"}
    await show(ctx, chat, BULK_INTRO, bulk_sections_markup())


BULK_TEXT_EXT = (".txt", ".csv", ".tsv")


def bulk_buttons():
    return markup([[("Download current data (xlsx)", "bk:export", "primary")],
                   [("Other section", "bk:sections"), ("Cancel", "menu", "danger")]])


async def bulk_accept(ctx, chat, b, upload, label, source=None, ai_read=False):
    if source is not None:
        try:
            await source.delete()                                     # keep the chat tidy
        except Exception:
            pass
    b.update(upload=upload, filename=label, keys=bulk.default_keys(b["key"], b["table"]["headers"]), ai=ai_read)
    await show_bulk_keys(ctx, chat)


async def bulk_ai_rows(ctx, b, text):
    """Free text with no header row: let Gemini lay it out in the section's columns. The result still goes through
    the same checks and preview as an Excel file. Raises bulk.UploadError with a message for the person."""
    day = ai_day()
    if not config.GEMINI_API_KEY:
        raise bulk.UploadError("The text has no header row, and Gemini is not set up to read free text. "
                               "Add the header line shown above, or send an .xlsx file.")
    if not ai_allowed("bulk"):
        raise bulk.UploadError("The text has no header row, and " + ai.cap_notice("bulk", STATE, day)
                               + " Add the header line shown above, or send an .xlsx file.")
    if len(text) > bulk.AI_MAX_CHARS:
        raise bulk.UploadError(f"The text has no header row and is too long for Gemini to read "
                               f"({len(text):,} of {bulk.AI_MAX_CHARS:,} characters). Add the header line, or send an .xlsx file.")
    sheet = ctx.application.bot_data["sheet"]
    vctx = await run(bulk.build_ctx, sheet)
    system = bulk.ai_system(b["key"], b["table"], vctx)
    ai.take(STATE, "bulk", day)
    save_state()
    data, reason = await ai.ask(system, text, models=config.GEMINI_PARSE_MODELS, json_mode=True, schema=bulk.AI_SCHEMA,
                                max_tokens=8000, temperature=0.0, total_timeout=60)
    if data is None:
        why = {ai.QUOTA: "Gemini is out of free quota right now.", ai.NO_KEY: "Gemini is not set up."}.get(
            reason, "Gemini did not give an answer I can use.")
        raise bulk.UploadError(why + " Add the header line shown above, or send an .xlsx file.")
    return bulk.rows_from_ai(data, b["key"], b["table"]["headers"])


async def bulk_from_text(ctx, chat, b, text, label, source=None):
    """A .txt/.csv/.tsv file or a pasted message. Same strict header rule as Excel; Gemini only steps in when the
    text has no header row at all."""
    prompt = bulk.intro_html(b["table"])
    ai_read = False
    try:
        try:
            upload = await asyncio.to_thread(bulk.read_text, text, b["key"], b["table"]["headers"])
        except bulk.NoHeader as e:
            await ctx.bot.send_chat_action(chat, "typing")
            try:
                upload = await bulk_ai_rows(ctx, b, text)
            except bulk.UploadError as e2:
                raise bulk.UploadError(f"{e}\n\n{e2}")
            ai_read, label = True, label + " (read by Gemini)"
    except bulk.UploadError as e:
        await show(ctx, chat, f"<b>I cannot use that text.</b>\n<pre>{esc(str(e))}</pre>\n" + prompt, bulk_buttons())
        return
    except Exception:
        log.exception("bulk text failed")
        await show(ctx, chat, "<b>I could not read that text.</b>\n\n" + prompt, bulk_buttons())
        return
    await bulk_accept(ctx, chat, b, upload, label, source, ai_read)


@authorized
async def on_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    b = ctx.user_data.get("bulk")
    doc = update.message.document
    if not b or b.get("stage") != "await_file":
        await show(ctx, chat, "I only take files during a bulk update. Send /bulk and pick a section first.",
                   markup([[("Menu", "menu")]]), new=True)
        return
    prompt = bulk.intro_html(b["table"])
    buttons = bulk_buttons()
    name = (doc.file_name or "").lower()
    is_text = name.endswith(BULK_TEXT_EXT)
    if not (name.endswith(".xlsx") or is_text):
        await show(ctx, chat, "<b>Please send an .xlsx file</b> (an Excel workbook), a .txt or .csv file, or paste "
                              "the rows as a message.\n\n" + prompt, buttons)
        return
    if doc.file_size and doc.file_size > bulk.MAX_UPLOAD_BYTES:
        await show(ctx, chat, "<b>That file is larger than 5 MB.</b>\n\n" + prompt, buttons)
        return
    try:
        data = bytes(await (await ctx.bot.get_file(doc.file_id)).download_as_bytearray())
    except Exception:
        log.exception("bulk download failed")
        await show(ctx, chat, "<b>I could not download that file.</b>\n\n" + prompt, buttons)
        return
    if is_text:
        await bulk_from_text(ctx, chat, b, bulk.decode_text(data), doc.file_name, update.message)
        return
    try:
        upload = await asyncio.to_thread(bulk.read_upload, data, b["key"], b["table"]["headers"])
    except bulk.UploadError as e:
        await show(ctx, chat, f"<b>I cannot use that file.</b>\n<pre>{esc(str(e))}</pre>\n" + prompt, buttons)
        return
    except Exception:
        log.exception("bulk upload failed")
        await show(ctx, chat, "<b>I could not read that file.</b>\n\n" + prompt, buttons)
        return
    await bulk_accept(ctx, chat, b, upload, doc.file_name, update.message)


FIND_TOP, FIND_PAGE = 10, 20
SORT_LABEL = {"new": "newest first", "old": "oldest first", "big": "largest first"}
SORT_NEXT = {"new": "old", "old": "big", "big": "new"}


def parse_find_args(text):
    """'coffee 1405-07' -> ('coffee', '1405-07'). A month is optional; words must all match."""
    month, words = None, []
    for w in text.split():
        n = norm(w)
        if month is None and re.fullmatch(r"\d{4}-\d{1,2}", n) and int(n[:4]) < 1700:
            month = f"{int(n[:4]):04d}-{int(n[5:]):02d}"
        else:
            words.append(w)
    return " ".join(words), month


async def start_find(ctx, chat, text):
    q, month = parse_find_args(text)
    ctx.user_data["find"] = {"q": q, "month": month, "sort": "new", "view": "top", "page": 0}
    await show_find(ctx, chat)


async def show_find(ctx, chat, view=None, page=None):
    st = ctx.user_data.get("find")
    if not st:
        await show_menu(ctx, chat, "That search is no longer active. Send /find again.")
        return
    st["view"] = view or st["view"]
    if page is not None:
        st["page"] = page
    snap = await run(ctx.application.bot_data["sheet"].snapshot, True)
    hits = reports.find(snap, st["q"], st["month"], st["sort"])
    net = sum(t["amount"] for t in hits)
    sort_btn = (f"Sort: {SORT_LABEL[st['sort']]}", "fd:sort")
    if st["view"] == "sum":
        text = views.sum_html(st["q"], st["month"], reports.sum_up(hits))
        rows = [[("Show all", "fd:p:0", "primary"), ("Back to top", "fd:top")],
                [("Export CSV", "fd:csv"), ("Menu", "menu")]]
    elif st["view"] == "page":
        pages = max(1, -(-len(hits) // FIND_PAGE))
        st["page"] = min(max(st["page"], 0), pages - 1)
        text = views.find_html(st["q"], st["month"], SORT_LABEL[st["sort"]], hits,
                               st["page"] * FIND_PAGE, FIND_PAGE, net, st["page"], pages)
        nav = []
        if st["page"] > 0:
            nav.append(("Previous", f"fd:p:{st['page'] - 1}"))
        if st["page"] < pages - 1:
            nav.append(("Next", f"fd:p:{st['page'] + 1}", "primary"))
        rows = ([nav] if nav else []) + [[("Sum up", "fd:sum"), ("Back to top", "fd:top")],
                                         [sort_btn, ("Export CSV", "fd:csv")], [("Menu", "menu")]]
    else:
        text = views.find_html(st["q"], st["month"], SORT_LABEL[st["sort"]], hits, 0, FIND_TOP, net)
        first = ([("Show all (" + str(len(hits)) + ")", "fd:p:0", "primary")] if len(hits) > FIND_TOP else [])
        rows = [first + [("Sum up", "fd:sum")], [sort_btn, ("Export CSV", "fd:csv")], [("Menu", "menu")]]
    await show(ctx, chat, text, markup(rows))


async def send_find_csv(ctx, chat):
    st = ctx.user_data.get("find")
    if not st:
        return
    snap = await run(ctx.application.bot_data["sheet"].snapshot, True)
    hits = reports.find(snap, st["q"], st["month"], "old")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Category", "Sub-category", "Description", "Amount", "Type", "Sheet row"])
    for t in hits:
        w.writerow([csv_safe(x) for x in (t["date"], t["cat"], t["sub"], t["desc"], f"{t['amount']:g}", t["type"], t["row"])])
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")           # BOM so Excel reads Persian text
    await ctx.bot.send_document(chat, document=io.BytesIO(data), filename="didbaan_find.csv",
                                caption=f"{len(hits)} entries for {views.find_title(st['q'], st['month'])}")


@authorized
async def cmd_find(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    if not ctx.args:
        ctx.user_data["await_find"] = True
        await show(ctx, chat, "<b><u>Search entries</u></b>\nType what to look for. Every word must match "
                              "the category, sub-category, description or date; a number also matches an "
                              "amount. Add a month to limit it, for example <code>coffee 1405-07</code>.",
                   markup([[("Cancel", "menu", "danger")]]))
        return
    await start_find(ctx, chat, " ".join(ctx.args))


@authorized
async def cmd_setup(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    await show(ctx, chat, "Checking the sheet and applying one-time fixes...")
    report = await run(ctx.application.bot_data["sheet"].setup)
    await show_menu(ctx, chat, "<b>Setup finished</b>\n" + esc("\n".join(f"- {r}" for r in report)))


@authorized
async def cmd_check(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    issues = await run(ctx.application.bot_data["sheet"].check_integrity, False)
    if not issues:
        await show(ctx, chat, "<b>Sheet check</b>\nEvery named range, total, chart and formula range "
                              "covers all rows.", markup([[("Menu", "menu")]]))
    else:
        await show(ctx, chat, "<b>Sheet check</b>\n" + esc("\n".join(f"- {i}" for i in issues)),
                   markup([[("Repair now", "check_fix", "primary"), ("Menu", "menu")]]))


@authorized
async def cmd_fixtypes(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    rows = await run(ctx.application.bot_data["sheet"].hardcoded_types)
    if not rows:
        await show_menu(ctx, chat, "Every entry already uses the Type formula.")
        return
    await show(ctx, chat, f"<b>{len(rows)}</b> entries have a typed Type instead of the formula "
                          "(for example Debt payments typed as Expense, which the dashboard misses). "
                          "Restore the formula on those rows?",
               markup([[("Restore", "fixtypes_yes", "primary"), ("Leave", "menu")]]))


@authorized
async def cmd_checkorder(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    issues = await run(ctx.application.bot_data["sheet"].order_issues)
    if not issues:
        await show_menu(ctx, chat, "Dates in Transactions are in order.")
        return
    lines = [f"row {r}: {d} sits below {p}" for r, d, p in issues[:15]]
    await show(ctx, chat, "<b>Rows out of date order</b>\n<pre>" + esc("\n".join(lines)) + "</pre>\n"
               "Move or fix these in the sheet; new entries are always placed by date.",
               markup([[("Menu", "menu")]]))


@authorized
async def cmd_width(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """/width opens the tuner; /width 30 sets the ruler directly; /width 0 turns it off."""
    uid = update.effective_user.id
    if ctx.args and ctx.args[0].isdigit():
        set_width(uid, int(ctx.args[0]))
    await show_width(ctx, update.effective_chat.id, uid)


@authorized
async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """/help shows the topics; /help dates (or undo, bills, charts ...) jumps straight to a topic."""
    chat = update.effective_chat.id
    arg = " ".join(ctx.args)
    key = helpdoc.find_topic(arg) if arg else None
    if key:
        await show(ctx, chat, helpdoc.topic_html(key), help_markup(key))
    else:
        note = f"I have no topic called '{arg}'." if arg else None
        await show(ctx, chat, helpdoc.index_html(note), help_markup())


async def cmd_balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """/balance 12m  = "I have 12 000 000 in total right now". The bot works out what you held before the first entry
    and carries it forward, so the Balance line follows your real money month after month."""
    sheet = ctx.application.bot_data["sheet"]
    snap = await run(sheet.snapshot)
    if ctx.args:
        amount = parse_amount(" ".join(ctx.args), allow_zero=True)
        if amount is None:
            await update.effective_message.reply_text("Send the total you have right now, for example /balance 12m")
            return
        opening = amount - sum(t["amount"] for t in snap["txs"])
        STATE["opening"] = opening
        reports.set_opening(opening)
        save_state()
    bal = reports.balance_at(snap)
    if bal is None:
        text = ("Net only adds up one month at a time, so money left from earlier months is not in it.\n"
                "Tell me what you have in total right now, for example <code>/balance 12m</code>, and the "
                "Balance line carries it forward every month.")
    else:
        text = (f"Balance now: <b>{money(bal)}</b>\nHeld before the first entry: {money(STATE['opening'])}\n"
                "To correct it, send /balance with what you really have, for example <code>/balance 12m</code>.")
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def cmd_whoami(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"Your Telegram user id is {update.effective_user.id}")


async def on_error(update, ctx: ContextTypes.DEFAULT_TYPE):
    log.error("Unhandled error", exc_info=ctx.error)


# ----------------------------------------------------------------------------
# Scheduled jobs
# ----------------------------------------------------------------------------
def when(delta):
    return "today" if delta == 0 else ("tomorrow" if delta == 1 else f"in {delta} days")


def build_reminders(sheet, today):
    msgs = []
    month = fmt(today)[:7]
    with STATE_LOCK:
        paid = set(STATE["debt_paid"].get(month, []))
    for d in sheet.debts():
        if not d["due"] or d["current"] <= 0 or d["name"] in paid:
            continue
        delta = next_occurrence_delta(d["due"], today)
        if delta in (3, 1, 0):
            msgs.append(f"Debt payment due <b>{when(delta)}</b>: {esc(d['name'])} (day {d['due']}). "
                        f"Minimum {money(d['minpay'])}, balance {money(d['current'])}.")
    for b in sheet.bills():
        if not b["due"] or b["paid"]:
            continue
        delta = (occurrence(today.year, today.month, b["due"]) - today).days
        if delta in (3, 1, 0):
            msgs.append(f"Bill due <b>{when(delta)}</b>: {esc(b['name'])} (day {b['due']}), "
                        f"about {money(b['amount'])}.")
        elif delta < 0:
            msgs.append(f"Bill <b>overdue by {-delta} day(s)</b>: {esc(b['name'])} (due on day {b['due']}). "
                        "Mark it paid under Bills when done.")
    if today.weekday() == 6:                 # Friday: weekly budget check
        s = reports.month_summary(sheet.snapshot(light=True), month)
        for u in s["usage"]:
            if u["type"] == "Expense" and u["pct"] > 0.85:
                tag = "over budget" if u["pct"] > 1 else "near its limit"
                msgs.append(f"{esc(u['cat'])} is <b>{tag}</b>: {money(u['actual'])} of {money(u['budget'])} "
                            f"({u['pct'] * 100:.0f}%).")
    return msgs


async def anchor_job(ctx: ContextTypes.DEFAULT_TYPE):
    """Keeps the Goals 'today' anchor current and rolls the sheet over at a new Jalali month."""
    sheet = ctx.application.bot_data["sheet"]
    today = today_j()
    month = fmt(today)[:7]
    try:
        await run(sheet.set_anchor, fmt(today))
        last = STATE.get("month")
        current = await run(sheet.get_dashboard_month)
        if last is None:
            if current == add_months(month, -1):         # selector was left on last month
                await run(sheet.set_dashboard_month, month)
        elif last != month:
            await run(sheet.set_dashboard_month, month)  # dashboard follows the new month
            await run(sheet.reset_bills)                 # Paid? flags start again
        STATE["month"] = month
        save_state()
        ctx.application.bot_data["status"] = None
    except Exception:
        log.exception("anchor job failed")


async def refresh_menus(ctx: ContextTypes.DEFAULT_TYPE):
    """At midnight (and after a restart) rewrite each person's live menu card to today's date and
    numbers, by editing the menu message itself. A message that has since become something else
    (a question, a report) is no longer tracked and is left alone."""
    today = fmt(today_j())
    with STATE_LOCK:
        stale = {uid: dict(m) for uid, m in STATE.get("menus", {}).items() if m.get("date") != today}
    if not stale:
        return
    try:
        text = await run(build_status, ctx.application.bot_data["sheet"])
    except Exception:
        log.exception("menu refresh: could not read the sheet; will retry")
        return
    ctx.application.bot_data["status"] = None
    for uid, m in stale.items():
        done = gone = False
        try:
            await ctx.bot.edit_message_text(fit(text, width_for(uid)), chat_id=int(uid), message_id=m["id"],
                                            parse_mode=ParseMode.HTML, reply_markup=markup(MENU))
            done = True
        except BadRequest as e:
            msg = str(e).lower()
            if "not modified" in msg:
                done = True
            elif "not found" in msg or "can't be edited" in msg or "can not be edited" in msg:
                gone = True                                   # the message was deleted
            else:
                log.warning("menu refresh for %s failed: %s", uid, e)
        except Exception as e:
            log.warning("menu refresh for %s failed: %s", uid, e)
        with STATE_LOCK:
            cur = STATE.get("menus", {}).get(uid)
            if cur and cur.get("id") == m["id"]:              # still the same live menu
                if done:
                    cur["date"] = today
                elif gone:
                    del STATE["menus"][uid]
    save_state()


async def reminder_job(ctx: ContextTypes.DEFAULT_TYPE):
    sheet = ctx.application.bot_data["sheet"]
    today = today_j()
    try:
        msgs = await run(build_reminders, sheet, today)
    except Exception:
        log.exception("reminder job failed")
        return
    for uid in config.ALLOWED:
        try:
            if msgs:
                await ctx.bot.send_message(uid, fit(views.reminders_html(msgs), width_for(uid)),
                                           parse_mode=ParseMode.HTML,
                                           reply_markup=markup([[("Open menu", "menu:new", "primary")]]))
            if today.day == 1:                           # last month's digest with a chart
                prev = add_months(fmt(today)[:7], -1)
                snap = await run(sheet.snapshot)
                caption = "<b>Last month in review</b>\n" + views.summary_html(reports.month_summary(snap, prev))
                if charts.AVAILABLE:
                    def render():
                        with CHART_LOCK:
                            return charts.dashboard(snap, prev)
                    png = await asyncio.to_thread(render)
                    await ctx.bot.send_photo(uid, png, caption=caption[:1000], parse_mode=ParseMode.HTML,
                                             reply_markup=dash_markup(prev))
                else:
                    await ctx.bot.send_message(uid, caption, parse_mode=ParseMode.HTML)
        except Exception:
            log.warning("could not message %s (has this user sent /start to the bot?)", uid)


async def nudge_job(ctx: ContextTypes.DEFAULT_TYPE):
    sheet = ctx.application.bot_data["sheet"]
    try:
        today = fmt(today_j())
        empty = await run(lambda: not any(t["date"] == today for t in sheet.tx_rows()))
    except Exception:
        log.exception("nudge job failed")
        return
    if empty:
        for uid in config.ALLOWED:
            try:
                await ctx.bot.send_message(uid, fit("Nothing has been logged today. Anything to add?", width_for(uid)),
                                           reply_markup=markup([[("Add expense", "act:expense", "danger"),
                                                                 ("Add income", "act:income", "success")]]))
            except Exception:
                pass


# -- bank SMS and notifications (see smsparse.py) ----------------------------------------------------------------
def load_sms_context(sheet):
    sheet.guard()
    return sheet.categories(force=True), sheet.tx_rows()


def sms_reason_text(reason):
    """Why the entry came from the built-in reader instead of Gemini (plain text, shown in italics)."""
    if reason == ai.CAP:
        return ai.cap_notice("sms", STATE, ai_day()) + " I read the amount myself; please check it."
    if reason == ai.QUOTA:
        return "Gemini is out of free quota right now. I read the amount myself; please check it."
    if reason in (ai.ERROR, ai.BLOCKED, ai.BAD_JSON):
        return "Gemini did not answer. I read the amount myself; please check it."
    return "I read the amount myself; please check it."


def sms_flow(item, cats, hist, cal):
    """A normal add-expense / add-income flow with everything the message told us already filled in."""
    kind = "income" if item["ttype"] == "Income" else "expense"
    f = {"kind": kind, "steps": list(FLOWS[kind]), "i": 0, "ttype": item["ttype"], "cats": cats, "hist": hist,
         "cal": cal, "label": "From a bank message", "amount": item["amount"], "suggest": item["amount"],
         "date": item["date"], "date_greg": item["date_greg"], "notes": []}
    pre = {"amount", "date"}
    if item.get("desc"):
        f["desc"] = S(item["desc"])
        f["default_desc"] = item["desc"]                    # so the "Use: ..." button keeps the payee
        pre.add("desc")
    if item.get("cat") and any(c["cat"] == item["cat"] and c["sub"] == item["sub"] and c["type"] == item["ttype"]
                               for c in cats):
        f["category"], f["sub"] = item["cat"], item["sub"]
        pre |= {"category", "sub"}
    f["prefilled"] = pre
    if item["source"] == "local":
        f["notes"].append(item.get("why") or "I read the amount myself; please check it.")
    elif item.get("cat") is None:
        f["notes"].append("Gemini could not pick a category. Choose one below.")
    if item.get("dup"):
        f["notes"].append("Heads up: an entry with this date and amount is already in the sheet.")
    skip_filled(f)
    return f


async def start_sms_item(ctx, chat, item):
    sc = ctx.user_data.get("sms_ctx") or {}
    f = sms_flow(item, sc.get("cats", []), sc.get("hist"), ctx.user_data.get("cal", "j"))
    ctx.user_data["flow"] = f
    await ask(ctx, chat)


async def next_sms(ctx, chat):
    """After a bank-message entry was saved: open the next one of the same batch. True when one was opened."""
    queue = ctx.user_data.get("sms_queue") or []
    if not queue:
        ctx.user_data.pop("sms_ctx", None)
        return False
    item = queue.pop(0)
    await start_sms_item(ctx, chat, item)
    return True


def sms_batch_html(items):
    lines = []
    for it in items:
        sign = "+" if it["ttype"] == "Income" else "-"
        where = f"{it['cat']}/{it['sub']}" if it.get("cat") else "category?"
        lines.append(f"{sign} {money(it['amount']):>12}  {trunc(where, 22)}")
        lines.append(f"  {it['date']}  {trunc(it.get('desc') or '-', 26)}" + ("  (already in sheet?)" if it.get("dup") else ""))
    ready = [i for i in items if i.get("cat") and not i.get("dup")]
    out = [views.heading(f"{len(items)} transactions found"), views.diff_block(lines)]
    if len(ready) < len(items):
        out.append("<i>Entries without a category, or that look already saved, are not part of Save all. "
                   "Use Review one by one for them.</i>")
    return "\n".join(out)


def sms_batch_markup(items):
    ready = [i for i in items if i.get("cat") and not i.get("dup")]
    rows = []
    if ready:
        rows.append([(f"Save {len(ready)}" + (" (all)" if len(ready) == len(items) else ""), "sms:all", "success")])
    rows.append([("Review one by one", "sms:each", "primary")])
    rows.append([("Cancel", "sms:cancel", "danger")])
    return markup(rows)


def commit_many(sheet, items, cats, who):
    """Saves several bank-message entries in one go; returns one receipt. Each is its own undo step."""
    lines, alerts, saved = [], [], 0
    for it in items:
        f = {"kind": "income" if it["ttype"] == "Income" else "expense", "ttype": it["ttype"], "category": it["cat"],
             "sub": it["sub"], "desc": S(it.get("desc") or ""), "amount": it["amount"], "date": it["date"]}
        msg = commit_tx(sheet, f, who)
        saved += 1
        sign = "+" if it["ttype"] == "Income" else "-"
        lines.append(f"{sign} {money(it['amount']):>12}  {trunc(it['cat'] + '/' + it['sub'], 24)}")
        m = re.search(r"Heads up:</b> (.*)$", msg)
        if m:
            alerts.append(strip_tags(m.group(1)))
    out = [views.heading(f"Saved {saved} entries"), views.diff_block(lines)]
    out += [f"<b>Heads up:</b> {esc(a)}" for a in uniq(alerts)]
    out.append("<i>Each one can be taken back with /undo, newest first.</i>")
    return "\n".join(out)


async def handle_sms(ctx, chat, text, who, source=None):
    """A plain message that looks like a bank SMS or notification: read it, then confirm with the usual buttons."""
    sheet = ctx.application.bot_data["sheet"]
    await ctx.bot.send_chat_action(chat, "typing")
    try:
        cats, txs = await run(load_sms_context, sheet)
    except LayoutError as e:
        await show_menu(ctx, chat, esc(str(e)))
        return
    except Exception:
        log.exception("sms: could not read the sheet")
        await show_menu(ctx, chat, "I could not read the sheet just now. Please send the message again in a minute.")
        return
    items, reason = await smsparse.parse(text, cats, txs, STATE, ai_day())
    save_state()
    if source is not None:                                   # the message holds card and balance details: do not keep it
        try:
            await source.delete()
        except Exception:
            pass
    if not items:
        why = ("Gemini found no transaction in that message." if reason == "none"
               else sms_reason_text(reason).replace(" I read the amount myself; please check it.", ""))
        await show(ctx, chat, "<b>I could not find a transaction in that message.</b>\n<i>" + esc(why) + "</i>\n"
                              "Use the menu to add it by hand.", markup(MENU), new=True, menu=True)
        return
    why = sms_reason_text(reason) if reason not in (ai.OK, "none") else None
    for it in items:
        it["dup"] = smsparse.duplicate_of(it, txs) is not None
        if why and it["source"] == "local":
            it["why"] = why
    ctx.user_data["sms_ctx"] = {"cats": cats, "hist": reports.history({"txs": txs})}
    if len(items) == 1:
        ctx.user_data["sms_queue"] = []
        ctx.user_data["panel"] = None
        await start_sms_item(ctx, chat, items[0])
        return
    ctx.user_data["sms_batch"] = items
    ctx.user_data["panel"] = None
    await show(ctx, chat, sms_batch_html(items), sms_batch_markup(items), new=True)


async def handle_sms_action(ctx, chat, act, who):
    items = ctx.user_data.get("sms_batch")
    if not items:
        await show_menu(ctx, chat, "That list of bank messages is no longer active.")
        return
    sheet = ctx.application.bot_data["sheet"]
    if act == "cancel":
        for k in ("sms_batch", "sms_queue", "sms_ctx"):
            ctx.user_data.pop(k, None)
        await show_menu(ctx, chat, "Cancelled.")
    elif act == "all":
        ready = [i for i in items if i.get("cat") and not i.get("dup")]
        ctx.user_data.pop("sms_batch", None)
        left = [i for i in items if i not in ready]
        try:
            msg = await run(commit_many, sheet, ready, ctx.user_data.get("sms_ctx", {}).get("cats", []), who)
        except Exception as e:
            log.exception("sms batch save failed")
            await show_menu(ctx, chat, esc(f"Could not save: {e}"))
            return
        ctx.application.bot_data["status"] = None
        await show(ctx, chat, msg)
        ctx.user_data["panel"] = None
        ctx.user_data["sms_queue"] = left
        if not await next_sms(ctx, chat):
            await show_menu(ctx, chat)
    elif act == "each":
        ctx.user_data.pop("sms_batch", None)
        ctx.user_data["sms_queue"] = list(items)
        await next_sms(ctx, chat)


SMS_HELP = ("<b><u>Bank messages</u></b>\nPaste or forward a bank SMS or app notification here as a normal message. "
            "I read the amount, whether it was money in or out, the date and the payee, suggest a category from your "
            "own list, and ask you to confirm. Several messages pasted together become one list.\n"
            "<blockquote>The message is deleted from the chat after it is read, because it can hold card and balance "
            "details. Card-number-like digits are hidden before anything is sent to Gemini.\n"
            "On Android: share the SMS to Telegram, to this chat.</blockquote>")


@authorized
async def cmd_sms(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    text = " ".join(ctx.args) if ctx.args else ""
    if text and smsparse.looks_like_sms(text):
        await handle_sms(ctx, chat, text, update.effective_user.first_name or "someone", update.message)
        return
    await ctx.bot.send_message(chat, SMS_HELP + "\n" + ai_left_line("sms"), parse_mode=ParseMode.HTML,
                               reply_markup=markup([[("Menu", "menu:new", "primary")]]))


# -- forecast (see forecast.py; the numbers and charts are made on the bot, Gemini only writes the note) ------------
FC_SYSTEM = """You are a calm, practical money coach in a private budget bot. You get a JSON forecast that the app computed from the person's own entries (month-end projection, next months, categories against budget, weekday pattern, goals, debts).
Write {n} short observations about what is likely to happen and which behaviour could change it. Each: the expected outcome with its number from the JSON, the likely reason, and one small step with an amount.
Rules: use ONLY numbers that appear in the JSON, never add or invent figures; call goals and debts by name; if the data is thin say so in one line. No investment, tax or legal advice. Be kind, never scolding.
Write in {language}. Telegram HTML: only <b> and <i>. Plain dash for list items. At most 140 words."""
FC_CACHE = {}


def fc_markup(kind="all"):
    ai_label = "AI note" + (f" ({ai.left(STATE, 'forecast', ai_day())} left)" if config.GEMINI_API_KEY else "")
    return markup([
        [("Month end", "fc:month"), ("Next months", "fc:months")],
        [("Categories", "fc:cats"), ("Goals", "fc:goals")],
        [("Weekdays", "fc:weekday"), ("Debts", "fc:debts")],
        [("All charts", "fc:all"), (ai_label, "fc:ai", "primary")],
        [("Insights", "act:insights"), ("Menu", "menu:new", "primary")]])


async def forecast_for(ctx):
    """The forecast dict, reused for 5 minutes so flipping between charts does not re-read the sheet."""
    cache = ctx.application.bot_data.get("fc_cache")
    now = asyncio.get_running_loop().time()
    if cache and now - cache[0] < 300:
        return cache[1]
    sheet = ctx.application.bot_data["sheet"]
    snap = await run(sheet.snapshot)
    fc = await asyncio.to_thread(forecast.build, snap, today_j())
    ctx.application.bot_data["fc_cache"] = (now, fc)
    return fc


async def send_forecast(ctx, chat, kind="all", old_msg=None):
    try:
        await ctx.bot.send_chat_action(chat, "upload_photo")
        fc = await forecast_for(ctx)
    except LayoutError:
        raise
    except Exception:
        log.exception("forecast failed")
        await ctx.bot.send_message(chat, "I could not read the sheet just now. Please try again in a minute.")
        return
    caption = views.forecast_html(fc, kind)
    if old_msg:
        await strip_keyboard(ctx, chat, old_msg)
    if not (fc.get("month_end") or fc.get("months")):
        await ctx.bot.send_message(chat, caption, parse_mode=ParseMode.HTML, reply_markup=fc_markup(kind))
        return
    if not charts.AVAILABLE:
        await ctx.bot.send_message(chat, caption, parse_mode=ParseMode.HTML, reply_markup=fc_markup(kind))
        return

    def render():
        with CHART_LOCK:
            return charts.forecast(kind, fc)
    png = await asyncio.to_thread(render)
    try:
        await ctx.bot.send_photo(chat, png, caption=caption, parse_mode=ParseMode.HTML, reply_markup=fc_markup(kind))
    except BadRequest:
        await ctx.bot.send_photo(chat, png, caption=strip_tags(caption)[:1000], reply_markup=fc_markup(kind))


def fc_payload(fc):
    """What Gemini may see of the forecast: numbers and category, goal and debt names. No curves, no descriptions."""
    out = {k: v for k, v in fc.items() if k not in ("notes", "enough")}
    me = dict(out.get("month_end") or {})
    for k in ("actual", "projection", "low_curve", "high_curve", "avg_curve"):
        me.pop(k, None)
    out["month_end"] = me or None
    if out.get("cats"):
        out["cats"] = [{k: v for k, v in c.items() if k != "color"} for c in out["cats"]]
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


async def send_forecast_note(ctx, chat, old_msg=None):
    """A short written read of the forecast: Gemini when allowed, otherwise the built-in notes, with the reason."""
    try:
        fc = await forecast_for(ctx)
    except LayoutError:
        raise
    except Exception:
        log.exception("forecast note failed")
        await ctx.bot.send_message(chat, "I could not read the sheet just now. Please try again in a minute.")
        return
    if old_msg:
        await strip_keyboard(ctx, chat, old_msg)
    day = ai_day()
    await ctx.bot.send_chat_action(chat, "typing")
    body, footer, status = None, "", ai.NO_KEY
    cached = FC_CACHE.get((day, json.dumps(fc.get("notes"))))
    if cached and cached[0] > datetime.now().timestamp() - 3600:
        body, footer, status = cached[1], "<i>Written by Gemini from the forecast numbers only.</i>", ai.OK
    elif fc.get("enough") and ai_allowed("forecast"):
        ai.take(STATE, "forecast", day)
        save_state()
        system = FC_SYSTEM.format(n="3", language=config.INSIGHTS_LANGUAGE)
        text, status = await ai.ask(system, fc_payload(fc), models=config.GEMINI_MODELS, max_tokens=6000,
                                    temperature=0.4, no_thinking=False, thinking_budget=1024, total_timeout=40)
        if text and len(text) > 40:
            body = insights.clean(text, {})
            footer = "<i>Written by Gemini from the forecast numbers only.</i>"
            FC_CACHE[(day, json.dumps(fc.get("notes")))] = (datetime.now().timestamp(), body)
        else:
            status = status if status != ai.OK else ai.BLOCKED
    elif fc.get("enough"):
        status = ai.why_not(STATE, "forecast", day)
    if not body:
        body = "\n".join("- " + esc(n) for n in fc.get("notes", [])) or \
            ("The forecast needs at least 3 full months of entries." if not fc.get("enough") else "Nothing stands out yet.")
        footer = "<i>Built-in notes.</i>"
    notice = ai_notice("forecast", status) if fc.get("enough") else ""
    await ctx.bot.send_message(chat, (notice + "\n\n" if notice else "") + views.heading("Forecast notes") + "\n" + body
                               + "\n" + footer, parse_mode=ParseMode.HTML, reply_markup=fc_markup("all"))


@authorized
async def cmd_forecast(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    kind = (ctx.args[0].lower() if ctx.args else config.FORECAST_DEFAULT)
    if kind == "notes":
        await send_forecast_note(ctx, update.effective_chat.id)
        return
    if kind not in charts.FC_ORDER:
        kind = "all"
    await send_forecast(ctx, update.effective_chat.id, kind)


# -- weekly and monthly coaching (see insights.py) -------------------------------------------------
INSIGHT_CACHE = {}                 # (kind, day, detail) -> (timestamp, html, written_by_ai, status); stops repeat taps burning quota
INSIGHT_TITLE = {"week": "Weekly review", "month": "Monthly review", "all": "Full review"}
DETAIL_FOOTER = {
    "totals": "Written by Gemini from totals only. Descriptions and dates never leave the bot.",
    "patterns": "Written by Gemini from totals, patterns found on the bot and labels that repeat. One-off descriptions and names stay here.",
    "full": "Written by Gemini from your entries, including descriptions."}


INSIGHT_PRIVACY = {
    "totals": "<b>What Gemini sees: totals only.</b>\nCategory totals and percentages. Goals and debts go as G1, D1. "
              "No descriptions, no dates, no names.",
    "patterns": "<b>What Gemini sees: totals and patterns.</b>\nCategory totals, patterns the bot found itself (vague entries, "
                "repeated small purchases, income spikes, months below zero), and labels that appear 3 or more times, "
                "such as a shop or an item. One-off descriptions, names and exact dates stay on the bot.",
    "full": "<b>What Gemini sees: your entries.</b>\nThe entries of the period with date, category, description and amount, "
            "plus the patterns above. On a free key Google may use this to improve its products and people may read "
            "it, so descriptions containing other people's names are shared too. Set INSIGHTS_DETAIL=patterns or totals "
            "in .env to share less."}


def ai_day():
    return fmt(today_j())


def ai_allowed(feature="insights"):
    """True while today's Gemini request count for this feature is under its hard cap (and a key is set)."""
    return ai.allowed(STATE, feature, ai_day())


def ai_left_line(feature):
    """One line for panels: how many AI calls are left today for this feature."""
    if not config.GEMINI_API_KEY:
        return "AI is off (no Gemini key): the built-in rules are used."
    d = ai_day()
    n = ai.left(STATE, feature, d)
    return (f"AI left today: <b>{n} of {ai.limit(feature)}</b>" if n
            else f"<b>AI limit reached</b> ({ai.limit(feature)} of {ai.limit(feature)} used today). It resets after midnight.")


def ai_notice(feature, status):
    """Tells the person why they got the built-in version instead of an AI one. '' when nothing needs saying."""
    if status == ai.CAP:
        return (f"<b>The daily AI limit is reached</b> ({ai.used(STATE, feature, ai_day())} of {ai.limit(feature)} used). "
                "This is the built-in version, made from the same numbers. AI is back after midnight.")
    if status == ai.QUOTA:
        return ("<b>Gemini is out of free quota right now</b> (Google's limit, not the bot's). "
                "This is the built-in version; try the AI one again later.")
    if status in (ai.ERROR, ai.BLOCKED, ai.BAD_JSON):
        return "<b>Gemini did not give a usable answer</b>, so this is the built-in version. Try again in a few minutes."
    return ""


async def build_insight(ctx, kind):
    """The review as (html, written_by_ai, status). html is None when there is nothing to talk about yet.
    status: ok, cached, no_key, cap, quota, error, blocked (anything but ok/cached/no_key means 'built-in version')."""
    sheet = ctx.application.bot_data["sheet"]
    today = today_j()
    detail = config.INSIGHTS_DETAIL
    key = (kind, fmt(today), detail)
    now = datetime.now().timestamp()
    cached = INSIGHT_CACHE.get(key)
    if cached:
        age, _, by_ai, st = now - cached[0], cached[1], cached[2], cached[3]
        if by_ai and (age < 3600 or not ai_allowed()):         # an AI text from today also answers once the cap is hit
            return cached[1], True, "cached"
        if not by_ai and ((st in (ai.CAP, ai.NO_KEY) and age < 3600) or age < 600):
            return cached[1], False, st
    snap = await run(sheet.snapshot)
    facts = insights.build_facts(snap, today, kind)         # everything is computed here, on the bot
    if not facts["entries"]:
        return None, False, "ok"
    names = insights.alias_names(snap)
    text, status = None, ai.NO_KEY
    if ai_allowed():
        payload = insights.remote_view(facts, detail)       # what is allowed to leave, by privacy level
        if detail == "full":
            payload["transactions"] = insights.ledger(snap, today, kind)
        ai.take(STATE, "insights", ai_day())
        save_state()
        try:
            text, status = await insights.generate(kind, payload, names, models=config.GEMINI_MODELS,
                                                   language=config.INSIGHTS_LANGUAGE, detail=detail)
        except Exception:
            log.exception("Gemini request failed")
            status = ai.ERROR
    else:
        status = ai.why_not(STATE, "insights", ai_day())
    title = INSIGHT_TITLE[kind] + (f" {facts['period'][6:]}" if kind == "month" else "")
    body = text or insights.fallback_text(kind, facts, names)
    out = views.heading(title) + "\n" + body
    if text:
        out += "\n<i>" + DETAIL_FOOTER[detail] + "</i>"
    INSIGHT_CACHE[key] = (now, out, bool(text), status)
    return out, bool(text), status


def insight_markup():
    return markup([[("Weekly review", "ins:week"), ("Monthly review", "ins:month")],
                   [("All time", "ins:all"), ("Forecast", "act:forecast", "primary")],
                   [("Menu", "menu:new", "primary")]])


def insights_panel_html():
    return "\n".join([
        views.heading("Insights"),
        "<blockquote>Coaching from your own entries: what totals hide, such as vague entries, many small purchases, "
        "loans logged as spending, spending after income spikes and the gap between goals and saving.\n"
        "All numbers are worked out on the bot; Gemini only writes the advice.</blockquote>",
        ai_left_line("insights"),
        "<i>Pick a review. A weekly and a monthly one also arrive on their own.</i>"])


def insights_panel_markup():
    return markup([[("Weekly review", "ins:week", "primary"), ("Monthly review", "ins:month", "primary")],
                   [("All time", "ins:all"), ("Forecast", "act:forecast")],
                   [("What Gemini sees", "ins:privacy")],
                   [("Menu", "menu:new")]])


async def show_insights_panel(ctx, chat):
    await show(ctx, chat, insights_panel_html(), insights_panel_markup())


async def send_insight(ctx, chat, kind):
    """Shows the review in place. A 'working' line goes first, so the person is never left looking at nothing."""
    title = views.heading(INSIGHT_TITLE[kind])
    await show(ctx, chat, title + "\n<i>Reading your sheet and writing the review. This can take up to half a minute.</i>")
    try:
        text, _, status = await build_insight(ctx, kind)
    except Exception:
        log.exception("insight failed")
        await show(ctx, chat, "I could not read the sheet just now. Please try again in a minute.", insight_markup())
        return
    if not text:
        text = "There is not enough data for this review yet. Log a few entries first."
    notice = ai_notice("insights", status)
    await show(ctx, chat, (notice + "\n\n" if notice else "") + text, insight_markup())


@authorized
async def cmd_insights(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat.id
    arg = ctx.args[0].lower() if ctx.args else ""
    off = STATE["insights"]["off"]
    if not arg:
        await show_insights_panel(ctx, chat)
    elif arg in ("on", "off"):
        if arg == "off" and str(chat) not in off:
            off.append(str(chat))
        elif arg == "on" and str(chat) in off:
            off.remove(str(chat))
        save_state()
        await ctx.bot.send_message(chat, "Scheduled reviews are " + ("off" if arg == "off" else "on")
                                   + " for you. /insights still works any time.")
    elif arg in ("week", "month", "all"):
        await send_insight(ctx, chat, arg)
    elif arg == "privacy":
        await ctx.bot.send_message(chat, INSIGHT_PRIVACY[config.INSIGHTS_DETAIL], parse_mode=ParseMode.HTML)
    else:
        await ctx.bot.send_message(chat, "Use /insights, /insights week, /insights month, /insights all, "
                                         "/insights privacy, /insights off or /insights on.")


async def insights_job(ctx: ContextTypes.DEFAULT_TYPE):
    today = today_j()
    sent = STATE["insights"]["sent"]
    due = []
    if today.togregorian().weekday() == config.INSIGHTS_WEEKDAY and sent.get("week") != fmt(today):
        due.append(("week", fmt(today)))
    if today.day == 1 and sent.get("month") != fmt(today)[:7]:
        due.append(("month", fmt(today)[:7]))
    for kind, key in due:
        sent[kind] = key                                     # mark first: a crash must not mean a double send
        save_state()
        try:
            text, _, status = await build_insight(ctx, kind)
        except Exception:
            log.exception("scheduled %s review failed", kind)
            continue
        if not text:
            continue
        notice = ai_notice("insights", status)
        for uid in config.ALLOWED:
            if str(uid) in STATE["insights"]["off"]:
                continue
            try:
                await ctx.bot.send_message(uid, fit((notice + "\n\n" if notice else "") + text, width_for(uid)),
                                           parse_mode=ParseMode.HTML, reply_markup=insight_markup())
            except Exception:
                log.warning("could not send the %s review to %s", kind, uid)


COMMANDS = [("start", cmd_start), ("menu", cmd_start), ("cancel", cmd_cancel),
            ("summary", cmd_summary), ("dashboard", cmd_dashboard), ("debts", cmd_debts),
            ("undo", cmd_undo), ("history", cmd_history), ("insights", cmd_insights), ("find", cmd_find), ("setup", cmd_setup), ("check", cmd_check),
            ("fixtypes", cmd_fixtypes), ("checkorder", cmd_checkorder), ("help", cmd_help),
            ("width", cmd_width), ("bulk", cmd_bulk), ("whoami", cmd_whoami), ("balance", cmd_balance),
            ("sms", cmd_sms), ("forecast", cmd_forecast)]


def schedule_jobs(jq):
    jq.run_once(anchor_job, 10)
    jq.run_daily(anchor_job, time(0, 5, tzinfo=config.TZ))
    jq.run_daily(refresh_menus, time(0, 0, 1, tzinfo=config.TZ))   # menu cards show the new day at 00:00
    jq.run_daily(refresh_menus, time(0, 1, 0, tzinfo=config.TZ))   # retry in case the sheet was unreachable
    jq.run_once(refresh_menus, 20)                                 # catch up after a restart or downtime
    jq.run_daily(reminder_job, time(config.REMINDER_HOUR, 0, tzinfo=config.TZ))
    if config.NUDGE_HOUR >= 0:
        jq.run_daily(nudge_job, time(config.NUDGE_HOUR, 0, tzinfo=config.TZ))
    if config.INSIGHTS_HOUR >= 0:
        jq.run_daily(insights_job, time(config.INSIGHTS_HOUR, 0, tzinfo=config.TZ))


def main():
    global STATE
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    for noisy in ("httpx", "httpcore"):          # their INFO lines print every request URL, which contains the bot token
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if not (config.TOKEN and config.SHEET_ID and config.ALLOWED):
        raise SystemExit("Set TELEGRAM_BOT_TOKEN, SHEET_ID and ALLOWED_USER_IDS (see .env.example).")
    STATE = load_state()
    reports.set_opening(STATE.get("opening"))
    sheet = Sheet()
    log.info("Didbaan bot v%s connected to sheet: %s", config.VERSION, sheet.sh.title)

    async def limit_threads(_app):
        # Sheet calls and chart renders are serialised by locks anyway, so a handful of workers is
        # plenty; the default pool can grow to 12+ threads, each with its own stack and allocator state.
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=3))

    app = Application.builder().token(config.TOKEN).post_init(limit_threads).build()
    app.bot_data["sheet"] = sheet
    for name, fn in COMMANDS:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_error_handler(on_error)

    schedule_jobs(app.job_queue)
    app.run_polling()


if __name__ == "__main__":
    main()
