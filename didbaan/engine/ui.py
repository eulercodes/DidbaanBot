"""Keyboards and small text helpers shared by every screen (platform neutral)."""
from __future__ import annotations

import re

from didbaan import helpdoc
from didbaan.engine.types import Button, Keyboard
from didbaan.util import trunc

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
    [("Recurring entries", "rc")],
    [("Undo last entry", "act:undo"), ("Search entries", "act:find")],
    [("Budgets and sharing", "ws"), ("My account", "acct")],
    [("Message width", "act:width")],
    [("Back to menu", "menu")],
]
# A viewer sees only what reads: no entries, no changes.
VIEWER_MENU = [
    [("Dashboard", "act:dashboard", "primary"), ("This month", "act:summary")],
    [("Insights", "act:insights", "primary"), ("Forecast", "act:forecast", "primary")],
    [("History", "act:recent"), ("Debts and goals", "act:debts")],
    [("Search entries", "act:find"), ("Budgets and sharing", "ws")],
    [("My account", "acct"), ("Help", "help")],
]
OPT_STYLE = {("save",): "success", ("date", "today"): "primary"}


def btn(item) -> Button:
    """(text, data[, style]) -> Button."""
    text, data, *rest = item
    return Button(text, data, rest[0] if rest and rest[0] else None)


def markup(rows) -> Keyboard:
    return [[btn(i) for i in row] for row in rows]


def menu_markup(role) -> Keyboard:
    return markup(VIEWER_MENU if role == "viewer" else MENU)


def flow_markup(opts, back) -> Keyboard:
    buttons = [btn((label, f"pick:{i}", OPT_STYLE.get(v))) for i, (label, v) in enumerate(opts)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    nav = [btn(("Back", "back"))] if back else []
    nav.append(btn(("Cancel", "cancel", "danger")))
    return rows + [nav]


def help_markup(key=None) -> Keyboard:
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
