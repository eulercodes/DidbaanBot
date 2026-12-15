"""Recurring entries: rent, salary, subscriptions that happen every month. Editors and owners manage them; a due one is
either posted by itself or offered to the editors with Post / Skip buttons (see jobs.Scheduler.recurring)."""
from __future__ import annotations

from didbaan.engine import screens
from didbaan.engine.ui import markup
from didbaan.util import esc, fmt, money, today_j, trunc


def line(r):
    sign = "+" if r["type"] == "Income" else "-"
    state = "" if r["active"] else "  (paused)"
    return f"{sign}{money(r['amount'])}  {esc(trunc(r['desc'] or r['sub'], 26))}  day {r['day']}, {'auto' if r['mode'] == 'auto' else 'asks'}{state}"


def this_month():
    return fmt(today_j())[:7]


async def show_list(c):
    items = await c.run(c.store.recurring)
    editor = c.role in ("editor", "owner")
    month = this_month()
    head = ["<b>Recurring entries</b>", "<i>Things that repeat every month. Each is either posted by itself on its day, "
            "or I ask you to confirm.</i>"]
    if not items:
        head.append("\nNone yet." + (" Tap Add to create one, for example your rent." if editor else ""))
    rows = [[(trunc(("+ " if r["type"] == "Income" else "- ") + (r["desc"] or r["sub"]) + f"  ({money(r['amount'])})", 38),
              f"rc:i:{r['row']}")] for r in items]
    pending = [r for r in items if r["active"] and r["last"] != month]
    if items:
        head.append("")
        head += [f"{'> ' if r in pending else '  '}{line(r)}" for r in items]
        if pending:
            head.append("<i>&gt; = not posted yet this month</i>")
    if editor:
        rows.append([("Add a recurring entry", "act:add_recurring", "primary")])
    rows.append([("Menu", "menu")])
    c.show("\n".join(head), markup(rows))


async def show_item(c, rid, note=None):
    items = await c.run(c.store.recurring)
    r = next((x for x in items if x["row"] == rid), None)
    if r is None:
        await show_list(c)
        return
    month = this_month()
    editor = c.role in ("editor", "owner")
    text = (f"<b>{esc(r['desc'] or r['sub'])}</b>\n<blockquote>{esc(r['cat'])} / {esc(r['sub'])}\n"
            f"{'Income' if r['type'] == 'Income' else 'Expense'}: <b>{money(r['amount'])}</b>\nEvery month on day {r['day']}\n"
            f"{'Posted by itself' if r['mode'] == 'auto' else 'I ask you to confirm'}\n"
            f"{'Active' if r['active'] else 'Paused'}; "
            f"{'handled for ' + month if r['last'] == month else 'not handled yet for ' + month}</blockquote>")
    if note:
        text = note + "\n\n" + text
    rows = []
    if editor:
        if r["active"] and r["last"] != month:
            rows.append([("Post this month's now", f"rc:post:{rid}", "success"), ("Skip this month", f"rc:skip:{rid}")])
        rows.append([("Pause" if r["active"] else "Resume", f"rc:pa:{rid}"),
                     ("Ask me instead" if r["mode"] == "auto" else "Post by itself", f"rc:mo:{rid}")])
        rows.append([("Delete", f"rc:del:{rid}", "danger")])
    rows.append([("Back", "rc"), ("Menu", "menu")])
    c.show(text, markup(rows))


async def handle(c, data):
    p = data.split(":")
    act = p[1] if len(p) > 1 else ""
    if act == "":
        await show_list(c)
        return
    rid = int(p[2])
    if act == "i":
        await show_item(c, rid)
        return
    if not c.need("editor"):
        return
    if act == "pa":
        r = next((x for x in await c.run(c.store.recurring) if x["row"] == rid), None)
        if r:
            await c.run(c.store.update_recurring, rid, active=not r["active"])
        await show_item(c, rid)
    elif act == "mo":
        r = next((x for x in await c.run(c.store.recurring) if x["row"] == rid), None)
        if r:
            await c.run(c.store.update_recurring, rid, mode="ask" if r["mode"] == "auto" else "auto")
        await show_item(c, rid)
    elif act == "del":
        c.show("<b>Delete this recurring entry?</b>\nEntries it already posted stay.",
               markup([[("Delete", f"rc:dely:{rid}", "danger"), ("Keep", f"rc:i:{rid}")]]))
    elif act == "dely":
        await c.run(c.store.delete_recurring, rid)
        await show_list(c)
    elif act in ("post", "skip"):
        await settle(c, rid, act == "post")


async def settle(c, rid, post):
    """Post this month's entry (or skip it). Works from the list, the item screen and the scheduler's question; whoever
    answers first wins and the others are told it is done."""
    res = await c.run(c.store.settle_recurring, rid, this_month(), post, c.uid)
    if res is None:
        await screens.show_menu(c, "That one was already handled this month (or no longer exists).")
        return
    c.eng.forget_status(c.ws["id"])
    if res["skipped"]:
        await screens.show_menu(c, "Skipped for this month.")
        return
    sign = "+" if res["amount"] > 0 else "-"
    await screens.show_menu(c, f"<b>Posted:</b> {sign}{money(abs(res['amount']))}  {esc(res['cat'])} / {esc(res['sub'])}  "
                               f"{esc(res['desc'])}  <code>{res['date']}</code>")
