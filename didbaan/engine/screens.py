"""The everyday screens. Each one reads through the workspace store and answers with `c.show` / `c.photo`."""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import time

from didbaan import charts, helpdoc, reports, views
from didbaan.engine import ui
from didbaan.engine.ui import markup
from didbaan.util import (
    add_months,
    csv_safe,
    esc,
    fmt,
    money,
    norm,
    parse_amount,
    parse_date,
    short_money,
    today_j,
    trunc,
)

log = logging.getLogger("didbaan.screens")

HISTORY_SIZE = 10
FIND_TOP, FIND_PAGE = 10, 20
SORT_LABEL = {"new": "newest first", "old": "oldest first", "big": "largest first"}
SORT_NEXT = {"new": "old", "old": "big", "big": "new"}
WIDTH_PRESETS = [("Compact", 20), ("Standard", 28), ("Wide", 36), ("Maximum", 44)]


# -- the menu card -----------------------------------------------------------------------------------------------------
def build_status(store, title):
    today = today_j()
    month = fmt(today)[:7]
    snap = store.snapshot(light=True, since=month)          # only this month's entries: the card must be quick
    return views.status_html(today, reports.month_summary(snap, month), reports.safe_to_spend(snap, today),
                             title=trunc(title, 28))


async def get_status(c):
    cache = c.eng.status_cache.get(c.ws["id"])
    now = time.monotonic()
    if cache and now - cache[0] < 45:
        return cache[1]
    try:
        text = await c.run(build_status, c.store, c.ws["name"])
    except Exception:
        log.exception("status failed")
        return "<b>Didbaan</b>"
    c.eng.status_cache[c.ws["id"]] = (now, text)
    return text


async def show_menu(c, note=None, new=False):
    if c.ws is None:
        c.show(note or "Welcome.", c.eng.kb_start())
        return
    text = await get_status(c)
    if note:
        text = f"{note}\n\n{text}"
    c.show(text, ui.menu_markup(c.role), new=new, menu=True)


# -- charts and numbers --------------------------------------------------------------------------------------------------
def dash_markup(month):
    return markup([
        [("Spending", f"dash:spending:{month}"), ("Budget", f"dash:budget:{month}")],
        [("Trend", f"dash:trend:{month}"), ("Pace", f"dash:pace:{month}")],
        [("Debts", f"dash:debts:{month}"), ("Goals", f"dash:goals:{month}")],
        [("Previous month", f"dash:all:{add_months(month, -1)}"), ("Next month", f"dash:all:{add_months(month, 1)}")],
        [("Menu", "menu:new", "primary")]])


async def send_chart(c, kind, month, old_msg=None):
    snap = await c.run(c.store.snapshot)
    today = today_j()
    s = reports.month_summary(snap, month)
    safe = reports.safe_to_spend(snap, today) if month == fmt(today)[:7] else None
    caption = views.summary_html(s, safe)
    if len(caption) > 1000:
        caption = caption[:990] + "</pre>"
    if old_msg is not None:
        c.strip(old_msg)
    if not charts.AVAILABLE:
        c.send(caption, dash_markup(month))
        return

    def render():
        with c.eng.chart_lock:
            return charts.dashboard(snap, month) if kind == "all" else charts.single(kind, snap, month)
    c.typing("photo")
    c.photo(await c.run(render), caption, dash_markup(month))


async def send_summary(c, month):
    snap = await c.run(c.store.snapshot, True)
    today = today_j()
    safe = reports.safe_to_spend(snap, today) if month == fmt(today)[:7] else None
    c.show(views.summary_html(reports.month_summary(snap, month), safe), ui.menu_markup(c.role))


async def show_debts_goals(c):
    snap = await c.run(c.store.snapshot)
    month = fmt(today_j())[:7]
    c.show(views.debts_goals_html(snap),
           markup([[("Debt chart", f"dash:debts:{month}"), ("Goal chart", f"dash:goals:{month}")], [("Menu", "menu")]]))


def fmt_month():
    return fmt(today_j())[:7]


def month_arg(args):
    month = fmt(today_j())[:7]
    if args and re.fullmatch(r"\d{4}-\d{1,2}", norm(args[0])) and int(norm(args[0])[:4]) < 1700:
        d = parse_date(norm(args[0]) + "-01")
        month = d[:7] if d else month
    return month


# -- history, repeat, undo -----------------------------------------------------------------------------------------------
async def show_recent(c, page=0):
    snap = await c.run(c.store.snapshot, True)
    txs, total, page, pages = reports.history_page(snap, page, HISTORY_SIZE)
    start = page * HISTORY_SIZE
    c.ud["recent"] = txs
    c.ud["hist_page"] = page
    nav = []
    if page > 0:
        nav.append((f"Newer {HISTORY_SIZE}", f"hist:{page - 1}"))
    if page < pages - 1:
        nav.append((f"Older {HISTORY_SIZE}", f"hist:{page + 1}", "primary"))
    editor = c.role in ("editor", "owner")
    buttons = [(f"Del {start + i + 1}", f"rdel:{i}") for i in range(len(txs))] if editor else []
    rows = ([nav] if nav else []) + [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    rows.append(([("Newest", "hist:0")] if page >= 2 else []) + [("Search", "act:find"), ("Menu", "menu")])
    tail = "\n<i>Newest first." + (" Delete only clears the entry.</i>" if editor else "</i>")
    c.show(views.history_html(txs, start, total, page, pages) + tail, markup(rows))


async def ask_delete(c, idx):
    if not c.need("editor"):
        return
    recent = c.ud.get("recent", [])
    if idx >= len(recent):
        await show_menu(c, "That list is out of date. Open History again.")
        return
    t = recent[idx]
    warn = ("\n<i>This was a debt or savings entry. Balances are not changed by deleting.</i>"
            if t["type"] in ("Debt", "Savings") else "")
    c.show(f"<b>Delete this entry?</b>\n{views.entries_html([t], 'Entry')}{warn}",
           markup([[("Delete", f"rdel_yes:{idx}", "danger"), ("Keep", f"hist:{c.ud.get('hist_page', 0)}")]]))


async def do_delete(c, idx):
    if not c.need("editor"):
        return
    recent = c.ud.get("recent", [])
    if idx >= len(recent):
        await show_menu(c, "That list is out of date. Open History again.")
        return
    await c.run(c.store.delete_entry, recent[idx]["row"])
    c.eng.forget_status(c.ws["id"])
    await show_recent(c, c.ud.get("hist_page", 0))


async def show_repeat(c):
    if not c.need("editor"):
        return
    snap = await c.run(c.store.snapshot, True)
    combos = reports.recent_combos(snap, 8)
    c.ud["combos"] = combos
    if not combos:
        await show_menu(c, "There are no entries to repeat yet.")
        return
    rows = [[(trunc(f"{x['sub']}: {x['desc'] or '-'} ({short_money(x['amount'])})", 40), f"rec:{i}")]
            for i, x in enumerate(combos)] + [[("Menu", "menu")]]
    c.show("<b>Repeat an entry</b>\nPick one; I will ask only for the amount and date.", markup(rows))


async def offer_undo(c):
    if not c.need("editor"):
        return
    rec = await c.run(c.store.last_undoable, c.uid)
    if not rec:
        await show_menu(c, "Nothing to undo.")
        return
    c.show(f"<b>Undo your last entry?</b>\n<blockquote>{esc(rec['date'])}  {esc(rec['cat'])} / {esc(rec['sub'])}\n"
           f"{esc(rec['desc']) or '-'}\n<b>{money(rec['amount'])}</b></blockquote>\n"
           "<i>The entry is removed and a debt or goal balance it moved is put back.</i>",
           markup([[("Undo it", "undo_yes", "danger"), ("Keep it", "menu")]]))


async def do_undo(c):
    if not c.need("editor"):
        return
    rec = await c.run(c.store.last_undoable, c.uid)
    if not rec:
        await show_menu(c, "Nothing to undo.")
        return
    await c.run(c.store.undo_entry, rec["row"])
    c.eng.forget_status(c.ws["id"])
    await show_menu(c, "Undone.")


# -- search --------------------------------------------------------------------------------------------------------------
FIND_PROMPT = ("<b><u>Search entries</u></b>\nType what to look for. Every word must match the category, sub-category, "
               "description or date; a number also matches an amount. Add a month to limit it, for example "
               "<code>coffee 1405-07</code>.")


def ask_find(c):
    c.ud["await"] = "find"
    c.show(FIND_PROMPT, markup([[("Cancel", "menu", "danger")]]))


def parse_find_args(text):
    month, words = None, []
    for w in text.split():
        n = norm(w)
        if month is None and re.fullmatch(r"\d{4}-\d{1,2}", n) and int(n[:4]) < 1700:
            month = f"{int(n[:4]):04d}-{int(n[5:]):02d}"
        else:
            words.append(w)
    return " ".join(words), month


async def start_find(c, text):
    q, month = parse_find_args(text)
    c.ud["find"] = {"q": q, "month": month, "sort": "new", "view": "top", "page": 0}
    await show_find(c)


async def show_find(c, view=None, page=None):
    st = c.ud.get("find")
    if not st:
        await show_menu(c, "That search is no longer active. Send /find again.")
        return
    st["view"] = view or st["view"]
    if page is not None:
        st["page"] = page
    snap = await c.run(c.store.snapshot, True)
    hits = reports.find(snap, st["q"], st["month"], st["sort"])
    net = sum(t["amount"] for t in hits)
    sort_btn = (f"Sort: {SORT_LABEL[st['sort']]}", "fd:sort")
    if st["view"] == "sum":
        text = views.sum_html(st["q"], st["month"], reports.sum_up(hits))
        rows = [[("Show all", "fd:p:0", "primary"), ("Back to top", "fd:top")], [("Export CSV", "fd:csv"), ("Menu", "menu")]]
    elif st["view"] == "page":
        pages = max(1, -(-len(hits) // FIND_PAGE))
        st["page"] = min(max(st["page"], 0), pages - 1)
        text = views.find_html(st["q"], st["month"], SORT_LABEL[st["sort"]], hits, st["page"] * FIND_PAGE, FIND_PAGE,
                               net, st["page"], pages)
        nav = []
        if st["page"] > 0:
            nav.append(("Previous", f"fd:p:{st['page'] - 1}"))
        if st["page"] < pages - 1:
            nav.append(("Next", f"fd:p:{st['page'] + 1}", "primary"))
        rows = ([nav] if nav else []) + [[("Sum up", "fd:sum"), ("Back to top", "fd:top")],
                                         [sort_btn, ("Export CSV", "fd:csv")], [("Menu", "menu")]]
    else:
        text = views.find_html(st["q"], st["month"], SORT_LABEL[st["sort"]], hits, 0, FIND_TOP, net)
        first = ([(f"Show all ({len(hits)})", "fd:p:0", "primary")] if len(hits) > FIND_TOP else [])
        rows = [first + [("Sum up", "fd:sum")], [sort_btn, ("Export CSV", "fd:csv")], [("Menu", "menu")]]
    c.show(text, markup(rows))


def csv_bytes(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows([[csv_safe(x) for x in r] for r in rows])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")           # BOM so Excel reads Persian text


async def send_find_csv(c):
    st = c.ud.get("find")
    if not st:
        return
    snap = await c.run(c.store.snapshot, True)
    hits = reports.find(snap, st["q"], st["month"], "old")
    rows = [["Date", "Category", "Sub-category", "Description", "Amount", "Type", "Added by"]]
    rows += [[t["date"], t["cat"], t["sub"], t["desc"], f"{t['amount']:g}", t["type"], t.get("by", "")] for t in hits]
    c.document(csv_bytes(rows), "didbaan_find.csv", f"{len(hits)} entries for {views.find_title(st['q'], st['month'])}")


# -- message width ---------------------------------------------------------------------------------------------------------
async def show_width(c):
    w = c.width
    state = f"a ruler of <b>{w}</b>" if w else "<b>no ruler</b> (off)"
    if not c.inc.caps.ruler:
        c.show("<b><u>Message width</u></b>\nThis chat app does not need the width ruler.", markup([[("Menu", "menu")]]))
        return
    rows = [[("Narrower", "wd:d:-2"), ("Wider", "wd:d:2", "primary")],
            [(f"{n} ({v})", f"wd:s:{v}") for n, v in WIDTH_PRESETS[:2]],
            [(f"{n} ({v})", f"wd:s:{v}") for n, v in WIDTH_PRESETS[2:]],
            [("Off", "wd:s:0"), ("Done", "menu", "success")]]
    c.show("<b><u>Message width</u></b>\nEvery message ends with an invisible ruler line so all the bubbles are the "
           f"same width. This one is using {state}.\n<blockquote>Tap Wider until the bubble stops getting wider, or a "
           "blank line appears under this text. Then tap Narrower once.</blockquote>\n"
           "<i>Phone and computer need different values. This is saved for you only.</i>", markup(rows))


async def set_width(c, value):
    v = max(0, min(80, int(value)))
    await c.run(c.acc.update_settings, c.uid, width=v)
    c.user["settings"]["width"] = v


# -- help -----------------------------------------------------------------------------------------------------------------
def show_help(c, arg=""):
    key = helpdoc.find_topic(arg) if arg else None
    if key:
        c.show(helpdoc.topic_html(key), ui.help_markup(key))
    else:
        note = f"I have no topic called '{arg}'." if arg else None
        c.show(helpdoc.index_html(note), ui.help_markup())


# -- balance, export, check --------------------------------------------------------------------------------------------------
async def cmd_balance(c, args):
    snap = await c.run(c.store.snapshot)
    if args:
        if not c.need("editor"):
            return
        amount = parse_amount(" ".join(args), allow_zero=True)
        if amount is None:
            c.show("Send the total you have right now, for example /balance 12m", ui.menu_markup(c.role))
            return
        await c.run(c.store.set_opening, amount - sum(t["amount"] for t in snap["txs"]))
        snap = await c.run(c.store.snapshot)
        c.eng.forget_status(c.ws["id"])
    bal = reports.balance_at(snap)
    if bal is None:
        text = ("Net only adds up one month at a time, so money left from earlier months is not in it.\n"
                "Tell me what you have in total right now, for example <code>/balance 12m</code>, and the "
                "Balance line carries it forward every month.")
    else:
        text = (f"Balance now: <b>{money(bal)}</b>\nHeld before the first entry: {money(snap['opening'])}\n"
                "To correct it, send /balance with what you really have, for example <code>/balance 12m</code>.")
    c.show(text, markup([[("Menu", "menu")]]))


def export_workbook(data):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    sheets = {
        "Entries": (["Date", "Category", "Sub-category", "Description", "Amount", "Type", "Added by"],
                    [[t["date"], t["cat"], t["sub"], t["desc"], t["amount"], t["type"], t.get("by", "")]
                     for t in data["entries"]]),
        "Categories": (["Category", "Sub-category", "Colour", "Type"],
                       [[x["cat"], x["sub"], x["color"], x["type"]] for x in data["categories"]]),
        "Budgets": (["Category", "Monthly budget", "Notes"], [[b["cat"], b["amount"], b["note"]] for b in data["budgets"]]),
        "Debts": (["Name", "Original", "Current", "Min. payment", "Rate", "Due day"],
                  [[d["name"], d["original"], d["current"], d["minpay"], d["rate"], d["due"]] for d in data["debts"]]),
        "Goals": (["Name", "Target", "Current", "Target date"],
                  [[g["name"], g["target"], g["current"], g["date"]] for g in data["goals"]]),
        "Bills": (["Name", "Due day", "Amount", "Paid"], [[b["name"], b["due"], b["amount"], b["paid"]] for b in data["bills"]]),
    }
    for name, (head, rows) in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(head)
        for r in rows:
            ws.append([csv_safe(x) if isinstance(x, str) else x for x in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def cmd_export(c):
    if c.ws is None:
        c.show("You are not in a budget yet.", c.eng.kb_start())
        return
    data = await c.run(c.store.export_all)
    c.typing("typing")
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", c.ws["name"]).strip("_") or "budget"
    c.document(await c.run(export_workbook, data), f"didbaan_{name}.xlsx",
               f"Everything in {c.ws['name']}, as a spreadsheet.")
    c.document(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"), f"didbaan_{name}.json",
               "The same data as JSON, for other programs.")
    c.show("Sent. These files hold your private data, so keep them somewhere safe.", markup([[("Menu", "menu")]]))


async def cmd_check(c):
    issues = await c.run(c.store.integrity)
    if not issues:
        c.show("<b>Data check</b>\nNothing looks wrong: every entry has a category, every budget row a category.",
               markup([[("Menu", "menu")]]))
    else:
        c.show("<b>Data check</b>\n" + esc("\n".join(f"- {i}" for i in issues)) +
               "\n<i>Nothing was changed. Add the missing categories under More, or fix the entries.</i>",
               markup([[("Menu", "menu")]]))
