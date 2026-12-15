"""Turns an Incoming into handler calls. Every handler lives in a module of its own; this file only decides which."""
from __future__ import annotations

import logging
import re

from didbaan import charts, config, helpdoc, smsparse, views
from didbaan.engine import ai_screens, bulkrun, flowrun, recurring, screens, ui, workspaces
from didbaan.engine.flows import PICK_ONLY, go_back, prompt_html
from didbaan.engine.ui import flow_markup, markup
from didbaan.util import esc

log = logging.getLogger("didbaan.router")

# Every command the bot answers (the Telegram adapter registers these; the help guide must mention each).
COMMANDS = ("start", "menu", "cancel", "help", "whoami", "summary", "dashboard", "debts", "history", "undo", "find",
            "insights", "forecast", "balance", "width", "sms", "bulk", "budgets", "new", "join", "link", "account",
            "export", "check", "recurring", "admin")

# Commands a person can use before they have a budget.
NO_BUDGET_OK = {"start", "menu", "join", "link", "help", "whoami", "new", "cancel", "account", "admin"}
CODE_RE = re.compile(r"^[A-Za-z0-9]{4}[- ]?[A-Za-z0-9]{4}$")


async def route(c):
    k = c.inc.kind
    if k == "command":
        await on_command(c)
    elif k == "callback":
        await on_callback(c)
    elif k == "file":
        await bulkrun.on_file(c)
    else:
        await on_text(c)


# -- commands ---------------------------------------------------------------------------------------------------------------
async def on_command(c):
    cmd, args = c.inc.command, c.inc.args
    if c.ws is None and cmd not in NO_BUDGET_OK:
        workspaces.onboarding_start(c)
        return
    if cmd in ("start", "menu"):
        if args and CODE_RE.match(" ".join(args)):          # a deep link: /start ABCD-EFGH
            await workspaces.do_join(c, " ".join(args))
        elif c.ws is None:
            workspaces.onboarding_start(c)
        else:
            await screens.show_menu(c, new=True)
    elif cmd == "cancel":
        if c.ws is None:
            workspaces.onboarding_start(c)
        else:
            await screens.show_menu(c, "Cancelled.", new=True)
    elif cmd == "help":
        screens.show_help(c, " ".join(args))
    elif cmd == "whoami":
        c.show(f"Your {c.inc.platform} id is {c.inc.user}.", markup([[("Menu", "menu")]]))
    elif cmd == "summary":
        await screens.send_summary(c, screens.month_arg(args))
    elif cmd == "dashboard":
        await screens.send_chart(c, "all", screens.month_arg(args))
    elif cmd == "debts":
        await screens.show_debts_goals(c)
    elif cmd == "history":
        await screens.show_recent(c)
    elif cmd == "undo":
        await screens.offer_undo(c)
    elif cmd == "find":
        if args:
            await screens.start_find(c, " ".join(args))
        else:
            screens.ask_find(c)
    elif cmd == "insights":
        await cmd_insights(c, args)
    elif cmd == "forecast":
        kind = args[0].lower() if args else config.FORECAST_DEFAULT
        if kind == "notes":
            await ai_screens.send_forecast_note(c)
        else:
            await ai_screens.send_forecast(c, kind if kind in charts.FC_ORDER else "all")
    elif cmd == "balance":
        await screens.cmd_balance(c, args)
    elif cmd == "width":
        if args and args[0].isdigit():
            await screens.set_width(c, int(args[0]))
        await screens.show_width(c)
    elif cmd == "sms":
        text = " ".join(args)
        if text and smsparse.looks_like_sms(text):
            await ai_screens.handle_sms(c, text)
        else:
            a = await ai_screens.load_ai(c)
            c.send(ai_screens.SMS_HELP + "\n" + ai_screens.ai_left_line(a, "sms"), markup([[("Menu", "menu:new", "primary")]]))
    elif cmd == "bulk":
        await bulkrun.cmd_bulk(c, args)
    elif cmd in ("budgets", "workspace", "share", "invite"):
        await workspaces.show_ws(c)
    elif cmd == "recurring":
        await recurring.show_list(c)
    elif cmd == "new":
        workspaces.onboarding_start(c, add=c.ws is not None)
    elif cmd == "join":
        if args:
            await workspaces.do_join(c, " ".join(args))
        else:
            await workspaces.ask_join(c)
    elif cmd == "link":
        if args:
            c.show("/link CODE only works from a chat that is new to this bot. To connect another app, send /link "
                   "(without a code) here and follow the steps.", markup([[("Menu", "menu")]]))
        else:
            await workspaces.make_link(c)
    elif cmd == "account":
        await workspaces.show_account(c)
    elif cmd == "export":
        await screens.cmd_export(c)
    elif cmd == "check":
        await screens.cmd_check(c)
    elif cmd == "admin":
        await cmd_admin(c)
    else:
        await screens.show_menu(c, "I do not know that command. Send /help for the list.", new=True) if c.ws \
            else workspaces.onboarding_start(c)


async def cmd_insights(c, args):
    arg = args[0].lower() if args else ""
    if not arg:
        await ai_screens.show_insights_panel(c)
    elif arg in ("on", "off"):
        st = await c.run(c.acc.update_settings, c.uid, insights=(arg == "on"))
        c.user["settings"] = st
        c.send("Scheduled reviews are " + arg + " for you. /insights still works any time.")
    elif arg in ("week", "month", "all"):
        await ai_screens.send_insight(c, arg)
    elif arg == "privacy":
        ai_screens.show_insight_privacy(c)
    else:
        c.send("Use /insights, /insights week, /insights month, /insights all, /insights privacy, /insights off or "
               "/insights on.")


async def cmd_admin(c):
    if c.inc.platform != "telegram" or not c.inc.user.isdigit() or int(c.inc.user) not in config.ADMINS:
        c.show("That command is for the person who runs the bot.", markup([[("Menu", "menu")]]))
        return
    import time
    st = await c.run(c.acc.stats)
    health = await c.run(c.acc.kv_get, "health", {}) or {}
    beat = health.get("beat")
    alive = f"{time.time() - beat:.0f}s ago" if beat else "never"
    err = health.get("last_error")
    c.show(f"<b>Usage</b> (counts only, never budget data)\nPeople: {st['users']}\nChat accounts: {st['identities']}\n"
           f"Budgets: {st['workspaces']}\nEntries: {st['entries']}\nSign-up: {config.SIGNUP_MODE}\n\n"
           f"<b>Health</b>\nScheduler last ticked: {alive}\nJob failures so far: {health.get('failures', 0)}"
           + (f"\nLast: {esc(err)}" if err else ""), markup([[("Menu", "menu")]]))


# -- buttons ----------------------------------------------------------------------------------------------------------------
async def on_callback(c):
    data = c.inc.data
    if data.startswith("onb:"):
        await on_onboarding(c, data[4:])
        return
    if data == "help":
        c.show(helpdoc.index_html(), ui.help_markup())
        return
    if data.startswith("help:") and data[5:] in helpdoc.BUILDERS:
        c.show(helpdoc.topic_html(data[5:]), ui.help_markup(data[5:]))
        return
    if data in ("menu", "menu:new", "cancel"):
        c.ud.pop("sms_queue", None)                       # leaving a batch of bank messages drops the rest
        c.ud.pop("sms_batch", None)
    if c.ws is None:
        if data == "acct":
            await workspaces.show_account(c)
        elif data.startswith("acct:"):
            await on_account(c, data[5:])
        else:
            workspaces.onboarding_start(c)
        return
    if data.startswith("ws"):
        await on_workspace(c, data)
    elif data == "acct" or data.startswith("acct:"):
        await on_account(c, data[5:])
    elif data.startswith("bk:"):
        await bulkrun.handle(c, data)
    elif data == "rc" or data.startswith("rc:"):
        await recurring.handle(c, data)
    else:
        await on_budget_callback(c, data)


async def on_budget_callback(c, data):
    ref = c.inc.ref
    if data == "menu":
        c.ud.pop("flow", None)
        await screens.show_menu(c)
    elif data == "menu:new":
        c.ud.pop("flow", None)
        c.strip(ref)
        c.detach()
        await screens.show_menu(c, new=True)
    elif data == "more":
        c.show("<b>More</b>", markup(ui.MORE if c.role != "viewer" else ui.VIEWER_MENU))
    elif data == "cancel":
        c.ud.pop("flow", None)
        await screens.show_menu(c, "Cancelled.")
    elif data == "act:summary":
        await screens.send_summary(c, screens.fmt_month())
    elif data == "act:dashboard":
        await screens.send_chart(c, "all", screens.fmt_month())
    elif data == "act:debts":
        await screens.show_debts_goals(c)
    elif data == "act:recent":
        await screens.show_recent(c)
    elif data.startswith("hist:"):
        await screens.show_recent(c, int(data[5:]))
    elif data == "act:insights":
        await ai_screens.show_insights_panel(c)
    elif data == "ins:privacy":
        ai_screens.show_insight_privacy(c)
    elif data in ("ins:week", "ins:month", "ins:all"):
        await ai_screens.send_insight(c, data[4:])
    elif data == "act:forecast":
        await ai_screens.send_forecast(c, "all")
    elif data == "fc:ai":
        await ai_screens.send_forecast_note(c, old_msg=ref)
    elif data.startswith("fc:") and data[3:] in ("all", *charts.FC_ORDER):
        await ai_screens.send_forecast(c, data[3:], old_msg=ref)
    elif data.startswith("sms:"):
        await ai_screens.handle_sms_action(c, data[4:])
    elif data == "act:repeat":
        await screens.show_repeat(c)
    elif data == "act:undo":
        await screens.offer_undo(c)
    elif data == "undo_yes":
        await screens.do_undo(c)
    elif data == "act:width":
        await screens.show_width(c)
    elif data.startswith("wd:"):
        _, kind, value = data.split(":")
        await screens.set_width(c, int(value) if kind == "s" else c.width + int(value))
        await screens.show_width(c)
    elif data == "act:find":
        screens.ask_find(c)
    elif data == "fd:top":
        await screens.show_find(c, "top", 0)
    elif data == "fd:sum":
        await screens.show_find(c, "sum")
    elif data.startswith("fd:p:"):
        await screens.show_find(c, "page", int(data[5:]))
    elif data == "fd:sort":
        st = c.ud.get("find")
        if st:
            st["sort"] = screens.SORT_NEXT[st["sort"]]
            st["page"] = 0
        await screens.show_find(c)
    elif data == "fd:csv":
        await screens.send_find_csv(c)
    elif data.startswith("dash:"):
        _, kind, month = data.split(":", 2)
        await screens.send_chart(c, kind, month, old_msg=ref)
    elif data.startswith("rec:"):
        combos = c.ud.get("combos", [])
        idx = int(data[4:])
        if idx < len(combos):
            await flowrun.begin(c, "repeat", combos[idx])
    elif data.startswith("rdel:"):
        await screens.ask_delete(c, int(data[5:]))
    elif data.startswith("rdel_yes:"):
        await screens.do_delete(c, int(data[9:]))
    elif data.startswith("act:"):
        c.ud.pop("flow", None)
        await flowrun.begin(c, data[4:])
    elif data == "back" and "flow" in c.ud:
        go_back(c.ud["flow"])
        await flowrun.ask(c)
    elif data.startswith("pick:") and "flow" in c.ud:
        f = c.ud["flow"]
        idx = int(data[5:])
        if idx < len(f.get("opts", [])):
            await flowrun.process(c, f["opts"][idx][1], True)
    else:
        await screens.show_menu(c, "That button is no longer active.")


async def on_onboarding(c, rest):
    if rest == "new":
        workspaces.onboarding_start(c, add=c.ws is not None)
    elif rest == "cancel":
        c.ud.pop("onb", None)
        c.ud.pop("await", None)
        if c.ws:
            await screens.show_menu(c)
        else:
            workspaces.onboarding_start(c)
    elif rest == "join":
        await workspaces.ask_join(c)
    elif rest.startswith("kind:"):
        await workspaces.onboarding_kind(c, rest[5:])
    elif rest == "name":
        await workspaces.onboarding_name(c)
    elif rest.startswith("cur:"):
        await workspaces.onboarding_currency(c, rest[4:])
    else:
        workspaces.onboarding_start(c)


async def on_workspace(c, data):
    if data == "ws":
        await workspaces.show_ws(c)
        return
    p = data.split(":")
    a = p[1] if len(p) > 1 else ""
    if a == "invite":
        await workspaces.invite_choose_role(c)
    elif a == "inv":
        await workspaces.make_invite(c, p[2])
    elif a == "revoke":
        await workspaces.revoke_invites(c)
    elif a == "members":
        await workspaces.show_members(c)
    elif a == "m":
        await workspaces.show_member(c, int(p[2]))
    elif a == "role":
        await workspaces.set_role(c, int(p[2]), p[3])
    elif a == "rm":
        await workspaces.ask_remove(c, int(p[2]))
    elif a == "rmyes":
        await workspaces.do_remove(c, int(p[2]))
    elif a == "switch":
        await workspaces.show_switch(c)
    elif a == "go":
        await workspaces.switch_to(c, int(p[2]))
    elif a == "new":
        workspaces.onboarding_start(c, add=True)
    elif a == "leave":
        await workspaces.ask_leave(c)
    elif a == "leaveyes":
        await workspaces.do_leave(c)
    elif a == "settings":
        await workspaces.show_settings(c)
    elif a == "rename":
        await workspaces.ask_rename(c)
    elif a == "cur" and len(p) > 2:
        await workspaces.set_currency(c, p[2])
    elif a == "cur":
        await workspaces.ask_currency(c)
    elif a == "kindmenu":
        await workspaces.kind_menu(c)
    elif a == "kind":
        await workspaces.set_kind(c, p[2])
    elif a == "ai" and len(p) > 2:
        await workspaces.set_ai(c, p[2] == "on")
    elif a == "ai":
        await workspaces.ask_ai(c)
    elif a == "del":
        await workspaces.ask_delete_ws(c)
    elif a == "delyes":
        await workspaces.do_delete_ws(c)
    else:
        await workspaces.show_ws(c)


async def on_account(c, rest):
    if rest == "":
        await workspaces.show_account(c)
    elif rest.startswith("t:"):
        await workspaces.toggle_setting(c, rest[2:])
    elif rest == "name":
        await workspaces.ask_name(c)
    elif rest == "link":
        await workspaces.make_link(c)
    elif rest == "export":
        await screens.cmd_export(c)
    elif rest == "del":
        await workspaces.ask_delete_account(c)
    elif rest == "delyes":
        await workspaces.do_delete_account(c)
    else:
        await workspaces.show_account(c)


# -- typed text --------------------------------------------------------------------------------------------------------------
async def on_text(c):
    text = c.inc.text
    if await bulkrun.on_text(c, text):
        return
    aw = c.ud.pop("await", None)
    if aw == "find":
        c.delete_source()
        await screens.start_find(c, text)
        return
    if aw == "join":
        c.delete_source()
        await workspaces.do_join(c, text)
        return
    if aw == "onb_name":
        c.delete_source()
        await workspaces.onboarding_name(c, text)
        return
    if aw == "onb_currency":
        c.delete_source()
        await workspaces.onboarding_create(c, text.strip()[:16] or "Toman")
        return
    if aw == "ws_rename":
        c.delete_source()
        await workspaces.do_rename(c, text)
        return
    if aw == "ws_currency":
        c.delete_source()
        await workspaces.set_currency(c, text.strip()[:16] or "Toman")
        return
    if aw == "acct_name":
        c.delete_source()
        await workspaces.do_name(c, text)
        return
    if c.ws is None:
        if CODE_RE.match(text.strip()):                   # somebody pastes an invite code without a command
            await workspaces.do_join(c, text)
        else:
            workspaces.onboarding_start(c)
        return
    f = c.ud.get("flow")
    if not f:
        if smsparse.looks_like_sms(text):                 # a bank SMS or notification pasted or forwarded
            await ai_screens.handle_sms(c, text)
            return
        await screens.show_menu(c, "Use the menu below.", new=True)
        return
    step = f["steps"][f["i"]]
    if step in PICK_ONLY:
        c.show("Please use the buttons.\n\n" + prompt_html(step, f), flow_markup(f["opts"], f["i"] > 0))
    else:
        c.delete_source()                                 # keep the chat clean; the panel shows the answer
        await flowrun.process(c, text, False)


__all__ = ["route", "esc", "views"]
