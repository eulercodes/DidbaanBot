"""Everything about people and budgets: starting one, joining one, sharing it, its settings, the account.

Roles: viewer (reads), editor (reads and writes entries and lists), owner (all that, plus members, invites, settings,
bulk update and deleting the budget). A budget can have several owners; it always keeps at least one.
"""
from __future__ import annotations

import logging

from didbaan import config, templates
from didbaan.accounts import INVITE_DAYS, AccountError, can
from didbaan.engine import screens
from didbaan.engine.ui import markup
from didbaan.util import esc, trunc

log = logging.getLogger("didbaan.workspaces")

ROLE_TEXT = {"owner": "Owner: full control, including members and settings",
             "editor": "Editor: can add and change entries and lists",
             "viewer": "Viewer: can look, but not change anything"}
ROLE_SHORT = {"owner": "owner", "editor": "editor", "viewer": "viewer"}
WELCOME = ("<b><u>Welcome to Didbaan</u></b>\nA private place for your money: entries, budgets, debts, goals and bills, "
           "with charts and reviews. Everything stays in your own budget; only people you invite can see it.\n")


# -- starting out -----------------------------------------------------------------------------------------------------------
def onboarding_start(c, add=False):
    c.ud["onb"] = {"add": bool(add)}
    c.ud.pop("await", None)
    rows = [[(templates.KIND_LABEL[k], f"onb:kind:{k}")] for k in templates.KIND_LABEL]
    rows.append([("I have an invite code", "onb:join")])
    if add:
        rows.append([("Cancel", "menu", "danger")])
    intro = "" if add else WELCOME + "\n"
    c.show(intro + "<b>What kind of budget do you want to start?</b>\n" + "\n".join(
        f"<b>{templates.KIND_LABEL[k]}</b>: {templates.KIND_BLURB[k]}" for k in templates.KIND_LABEL), markup(rows))


async def onboarding_kind(c, kind):
    if kind not in templates.KIND_LABEL:
        onboarding_start(c)
        return
    onb = c.ud.setdefault("onb", {})
    onb["kind"] = kind
    c.ud["await"] = "onb_name"
    default = templates.KIND_DEFAULT_NAME[kind]
    c.show(f"<b>{templates.KIND_LABEL[kind]} budget</b>\nWhat should it be called? Type a name, or use the suggestion.",
           markup([[(f"Use: {default}", "onb:name")], [("Back", "onb:new"), ("Cancel", "onb:cancel", "danger")]]))


async def onboarding_name(c, name=None):
    onb = c.ud.get("onb") or {}
    if "kind" not in onb:
        onboarding_start(c)
        return
    onb["name"] = (name or "").strip()[:80] or templates.KIND_DEFAULT_NAME[onb["kind"]]
    c.ud.pop("await", None)
    rows = [[(cur, f"onb:cur:{cur}") for cur in templates.CURRENCIES[:2]],
            [(cur, f"onb:cur:{cur}") for cur in templates.CURRENCIES[2:]],
            [("Other (type it)", "onb:cur:other")]]
    c.show(f"<b>{esc(onb['name'])}</b>\nWhich currency do you count in? It is only a label next to amounts.", markup(rows))


async def onboarding_currency(c, cur):
    onb = c.ud.get("onb") or {}
    if "kind" not in onb:
        onboarding_start(c)
        return
    if cur == "other":
        c.ud["await"] = "onb_currency"
        c.show("Type the name or code of your currency (up to 16 characters), for example <code>GBP</code>.",
               markup([[("Cancel", "onb:cancel", "danger")]]))
        return
    await onboarding_create(c, cur)


async def onboarding_create(c, currency):
    onb = c.ud.pop("onb", None) or {}
    c.ud.pop("await", None)
    try:
        ws = await c.run(c.acc.create_workspace, c.uid, onb.get("name"), onb.get("kind", "personal"), currency)
    except AccountError as e:
        await refresh(c)
        await show_after(c, esc(str(e)))
        return
    await refresh(c)
    note = f"<b>{esc(ws['name'])}</b> is ready."
    if ws["kind"] in ("couple", "family", "business"):
        note += "\nUse <b>Budgets and sharing</b> in More to invite " + {
            "couple": "your partner", "family": "your family", "business": "your team"}[ws["kind"]] + "."
    else:
        note += "\nSet monthly budgets with <b>More > Edit budget</b>, then add your first entry."
    await show_after(c, note)


async def refresh(c):
    """Reload the person's current budget after it changed."""
    from didbaan.store import WorkspaceStore
    c.ws = await c.run(c.acc.current, c.uid)
    c.store = WorkspaceStore(c.eng.db, c.ws["id"]) if c.ws else None
    c._shared = None
    c.user = await c.run(c.acc.user, c.uid)
    if c.ws:
        from didbaan.util import set_timezone
        set_timezone(c.ws["timezone"])


async def show_after(c, note):
    await screens.show_menu(c, note, new=False)


async def ask_join(c):
    c.ud["await"] = "join"
    c.show("<b>Join a budget</b>\nSend the invite code you were given, for example <code>ABCD-EFGH</code>.",
           markup([[("Cancel", "onb:cancel", "danger")]]))


async def do_join(c, code):
    if not await c.run(c.acc.rate_hit, f"join:{c.uid}", 8, 3600):
        c.show("Too many tries. Please wait a while and try again.", markup([[("Menu", "menu")]]))
        return
    try:
        ws = await c.run(c.acc.redeem_invite, c.uid, code)
    except AccountError as e:
        await refresh(c)
        c.ud.pop("await", None)
        if c.ws:
            await screens.show_menu(c, esc(str(e)))
        else:
            c.show(esc(str(e)) + "\n\nSend the code again, or start your own budget.", c.eng.kb_start())
        return
    c.ud.pop("await", None)
    c.ud.pop("onb", None)
    await refresh(c)
    await c.run(c.acc.audit, ws["id"], c.uid, "invite.redeem")
    await screens.show_menu(c, f"You joined <b>{esc(ws['name'])}</b> as {ROLE_SHORT[ws['role']]}.")
    await notify_owners_joined(c, ws)


async def notify_owners_joined(c, ws):
    """Tell the owners somebody joined (a message the bot starts itself, so it goes through the adapters' outbox)."""
    c.eng.queue_notice(ws["id"], f"{esc(c.who)} joined <b>{esc(ws['name'])}</b> as {ROLE_SHORT[ws['role']]}.",
                       only_owners=True, skip_user=c.uid)


# -- the budget panel -------------------------------------------------------------------------------------------------------
async def show_ws(c):
    if c.ws is None:
        c.show("You are not in a budget yet.", c.eng.kb_start())
        return
    members = await c.run(c.acc.members, c.ws["id"])
    mine = await c.run(c.acc.memberships, c.uid)
    lines = [f"<b>{esc(c.ws['name'])}</b>  <i>{templates.KIND_LABEL[c.ws['kind']].lower()} budget, "
             f"{esc(c.ws['currency'])}</i>", f"You are: {ROLE_TEXT[c.role]}.",
             f"People in it ({len(members)} of {templates.MAX_MEMBERS[c.ws['kind']]}):"]
    lines += [f"  {esc(m['name'])}: {m['role']}" for m in members]
    rows = []
    if c.role == "owner":
        rows.append([("Invite someone", "ws:invite", "primary"), ("Members", "ws:members")])
        rows.append([("Settings", "ws:settings")])
    else:
        rows.append([("Members", "ws:members")])
    if len(mine) > 1:
        rows.append([("Switch budget", "ws:switch")])
    rows.append([("New budget", "ws:new"), ("Leave this budget", "ws:leave")])
    rows.append([("Menu", "menu")])
    c.show("\n".join(lines), markup(rows))


async def show_switch(c):
    mine = await c.run(c.acc.memberships, c.uid)
    rows = [[(("> " if m["id"] == c.ws["id"] else "") + trunc(f"{m['name']} ({m['role']})", 34), f"ws:go:{m['id']}")]
            for m in mine]
    c.show("<b>Your budgets</b>\nTap one to work in it.", markup(rows + [[("Back", "ws"), ("Menu", "menu")]]))


async def switch_to(c, ws_id):
    await c.run(c.acc.set_active, c.uid, ws_id)
    await refresh(c)
    await screens.show_menu(c, f"Now in <b>{esc(c.ws['name'])}</b>.")


# -- invites ----------------------------------------------------------------------------------------------------------------
async def invite_choose_role(c):
    if not c.need("owner"):
        return
    if c.ws["kind"] == "personal":
        c.show("<b>This is a personal budget</b>, for one person. To share it, change it to a Couple, Family or "
               "Business budget. Your entries and lists stay exactly as they are.",
               markup([[("Couple (2 people)", "ws:kind:couple"), ("Family (up to 8)", "ws:kind:family")],
                       [("Business (up to 25)", "ws:kind:business")], [("Back", "ws")]]))
        return
    default = templates.DEFAULT_INVITE_ROLE[c.ws["kind"]]
    rows = [[(f"{r.capitalize()}{' (usual)' if r == default else ''}", f"ws:inv:{r}")] for r in ("editor", "viewer", "owner")]
    c.show("<b>Invite someone</b>\nWhat may they do?\n" + "\n".join(f"<b>{r.capitalize()}</b>: {ROLE_TEXT[r].split(': ')[1]}"
                                                                  for r in ("editor", "viewer", "owner")),
           markup(rows + [[("Back", "ws")]]))


async def make_invite(c, role):
    if not c.need("owner"):
        return
    try:
        code = await c.run(c.acc.create_invite, c.ws["id"], c.uid, role)
    except AccountError as e:
        c.show(esc(str(e)), markup([[("Back", "ws")]]))
        return
    link = c.eng.invite_link(c.inc.platform, code)
    how = f"They open this bot and send <code>/join {code}</code>"
    if link:
        how += f", or tap: {esc(link)}"
    c.show(f"<b>Invitation to {esc(c.ws['name'])}</b>\nCode: <code>{code}</code>\n"
           f"Role: {role}. Works once, for {INVITE_DAYS} days.\n\n{how}.\n"
           "<i>Only send it to the person you mean: anyone with the code can join.</i>",
           markup([[("Cancel invitations", "ws:revoke"), ("Back", "ws")]]))


async def revoke_invites(c):
    if not c.need("owner"):
        return
    n = await c.run(c.acc.revoke_invites, c.ws["id"], c.uid)
    c.show(f"{n} open invitation(s) cancelled.", markup([[("Back", "ws")]]))


# -- members ----------------------------------------------------------------------------------------------------------------
async def show_members(c):
    members = await c.run(c.acc.members, c.ws["id"])
    lines = [f"<b>People in {esc(c.ws['name'])}</b>"]
    lines += [f"  {esc(m['name'])}: {m['role']}" + (" (you)" if m["user_id"] == c.uid else "") for m in members]
    rows = []
    if c.role == "owner":
        rows += [[(trunc(f"{m['name']} ({m['role']})", 34), f"ws:m:{m['user_id']}")]
                 for m in members if m["user_id"] != c.uid]
        opens = await c.run(c.acc.open_invites, c.ws["id"])
        if opens:
            lines.append(f"<i>{len(opens)} invitation(s) waiting to be used.</i>")
    c.show("\n".join(lines), markup(rows + [[("Back", "ws")]]))


async def show_member(c, uid):
    if not c.need("owner"):
        return
    members = await c.run(c.acc.members, c.ws["id"])
    m = next((x for x in members if x["user_id"] == uid), None)
    if m is None:
        await show_members(c)
        return
    rows = [[(f"Make {r}", f"ws:role:{uid}:{r}")] for r in ("owner", "editor", "viewer") if r != m["role"]]
    rows.append([("Remove from budget", f"ws:rm:{uid}", "danger")])
    c.show(f"<b>{esc(m['name'])}</b>\nCurrently: {ROLE_TEXT[m['role']]}.", markup(rows + [[("Back", "ws:members")]]))


async def set_role(c, uid, role):
    if not c.need("owner"):
        return
    await c.run(c.acc.set_role, c.ws["id"], c.uid, uid, role)
    await show_members(c)


async def ask_remove(c, uid):
    if not c.need("owner"):
        return
    c.show("<b>Remove this person?</b>\nThey lose access to the budget straight away. Their entries stay.",
           markup([[("Remove", f"ws:rmyes:{uid}", "danger"), ("Keep", "ws:members")]]))


async def do_remove(c, uid):
    if not c.need("owner"):
        return
    await c.run(c.acc.remove_member, c.ws["id"], c.uid, uid)
    c.eng.forget_status(c.ws["id"])
    await show_members(c)


async def ask_leave(c):
    c.show(f"<b>Leave {esc(c.ws['name'])}?</b>\nYou will not see it any more unless somebody invites you again. "
           "Your entries stay in it.", markup([[("Leave", "ws:leaveyes", "danger"), ("Stay", "ws")]]))


async def do_leave(c):
    name = c.ws["name"]
    await c.run(c.acc.remove_member, c.ws["id"], c.uid, c.uid)
    await refresh(c)
    if c.ws:
        await screens.show_menu(c, f"You left <b>{esc(name)}</b>.")
    else:
        c.show(f"You left <b>{esc(name)}</b>. Start a budget of your own, or join another.", c.eng.kb_start())


# -- settings ---------------------------------------------------------------------------------------------------------------
async def show_settings(c):
    if not c.need("owner"):
        return
    st = await c.run(c.store.state)
    ai_line = "on" if st.get("ai_on") else "off"
    ai_hint = "" if config.GEMINI_API_KEY else " (this bot has no Gemini key, so it does nothing here)"
    c.show(f"<b>Settings of {esc(c.ws['name'])}</b>\nType: {templates.KIND_LABEL[c.ws['kind']]}\n"
           f"Currency label: {esc(c.ws['currency'])}\nTime zone: {esc(c.ws['timezone'])}\n"
           f"AI helpers (Gemini): {ai_line}{ai_hint}",
           markup([[("Rename", "ws:rename"), ("Currency", "ws:cur")], [("Change type", "ws:kindmenu"), ("AI helpers", "ws:ai")],
                   [("Delete this budget", "ws:del", "danger")], [("Back", "ws")]]))


async def ask_rename(c):
    if not c.need("owner"):
        return
    c.ud["await"] = "ws_rename"
    c.show("Type the new name of the budget.", markup([[("Cancel", "ws:settings", "danger")]]))


async def do_rename(c, text):
    c.ud.pop("await", None)
    await c.run(c.acc.update_workspace, c.ws["id"], c.uid, name=text)
    await refresh(c)
    c.eng.forget_status(c.ws["id"])
    await show_settings(c)


async def ask_currency(c):
    if not c.need("owner"):
        return
    rows = [[(cur, f"ws:cur:{cur}") for cur in templates.CURRENCIES[:2]], [(cur, f"ws:cur:{cur}") for cur in templates.CURRENCIES[2:]],
            [("Other (type it)", "ws:cur:other")], [("Back", "ws:settings")]]
    c.show("Which currency label do you want?", markup(rows))


async def set_currency(c, cur):
    if not c.need("owner"):
        return
    if cur == "other":
        c.ud["await"] = "ws_currency"
        c.show("Type the name or code of the currency.", markup([[("Cancel", "ws:settings", "danger")]]))
        return
    c.ud.pop("await", None)
    await c.run(c.acc.update_workspace, c.ws["id"], c.uid, currency=cur)
    await refresh(c)
    await show_settings(c)


async def kind_menu(c):
    if not c.need("owner"):
        return
    rows = [[(templates.KIND_LABEL[k] + (" (now)" if k == c.ws["kind"] else ""), f"ws:kind:{k}")] for k in templates.KIND_LABEL]
    c.show("<b>Change the type</b>\nThis only changes how many people fit in the budget. Categories, entries and "
           "everything else stay.", markup(rows + [[("Back", "ws:settings")]]))


async def set_kind(c, kind):
    if not c.need("owner"):
        return
    await c.run(c.acc.update_workspace, c.ws["id"], c.uid, kind=kind)
    await refresh(c)
    await show_ws(c)


async def ask_ai(c):
    if not c.need("owner"):
        return
    st = await c.run(c.store.state)
    if st.get("ai_on"):
        c.show("<b>AI helpers are on.</b> Reviews, forecast notes and bank-message reading may use Gemini.",
               markup([[("Turn off", "ws:ai:off", "danger"), ("Keep on", "ws:settings")]]))
        return
    c.show("<b>Turn on AI helpers?</b>\nWith them on, reviews, forecast notes and bank-message reading can send "
           "<b>summaries</b> of this budget (totals and category names; for bank messages the message text with card "
           "numbers hidden) to Google's Gemini service. Without them everything is worked out here, in the bot, with "
           "built-in rules. Every member of the budget is affected.",
           markup([[("Turn on", "ws:ai:on", "success"), ("Keep off", "ws:settings")]]))


async def set_ai(c, on):
    if not c.need("owner"):
        return
    await c.run(c.store.update_state, lambda s: s.__setitem__("ai_on", bool(on)))
    await c.run(c.acc.audit, c.ws["id"], c.uid, "workspace.ai", on=bool(on))
    await show_settings(c)


async def ask_delete_ws(c):
    if not c.need("owner"):
        return
    c.show(f"<b>Delete {esc(c.ws['name'])} for everybody?</b>\nEvery entry, debt, goal, bill and setting in it is "
           "erased for all its members. This cannot be undone. Tip: /export first.",
           markup([[("Delete everything", "ws:delyes", "danger"), ("Keep it", "ws:settings")]]))


async def do_delete_ws(c):
    if not c.need("owner"):
        return
    name = c.ws["name"]
    recips = await c.run(c.acc.recipients, c.ws["id"])
    await c.run(c.acc.delete_workspace, c.ws["id"], c.uid)
    c.eng.queue_notice(None, f"<b>{esc(name)}</b> was deleted by {esc(c.who)}.", skip_user=c.uid, to=recips)
    await refresh(c)
    if c.ws:
        await screens.show_menu(c, f"<b>{esc(name)}</b> was deleted.")
    else:
        c.show(f"<b>{esc(name)}</b> was deleted. Start a new budget whenever you like.", c.eng.kb_start())


# -- my account ---------------------------------------------------------------------------------------------------------------
async def show_account(c):
    idents = await c.run(c.acc.identities_of, c.uid)
    st = c.user["settings"]

    def sw(key):
        return "on" if st.get(key, True) is not False else "off"
    apps = ", ".join(i["platform"] for i in idents)
    c.show(f"<b>My account</b>\nName: {esc(c.who)}\nChat apps linked: {esc(apps)}\n"
           f"Bill and debt reminders: {sw('reminders')}\nEvening nudge: {sw('nudge')}\nScheduled reviews: {sw('insights')}",
           markup([[("Reminders: " + sw("reminders"), "acct:t:reminders"), ("Nudge: " + sw("nudge"), "acct:t:nudge")],
                   [("Reviews: " + sw("insights"), "acct:t:insights"), ("Change my name", "acct:name")],
                   [("Use another chat app", "acct:link"), ("Export my data", "acct:export")],
                   [("Delete my account", "acct:del", "danger")], [("Menu", "menu")]]))


async def toggle_setting(c, key):
    if key not in ("reminders", "nudge", "insights"):
        return
    now = c.user["settings"].get(key, True) is not False
    st = await c.run(c.acc.update_settings, c.uid, **{key: not now})
    c.user["settings"] = st
    await show_account(c)


async def ask_name(c):
    c.ud["await"] = "acct_name"
    c.show("What should I call you? Type a name (it is shown to the other people in your budgets).",
           markup([[("Cancel", "acct", "danger")]]))


async def do_name(c, text):
    c.ud.pop("await", None)
    await c.run(c.acc.rename_user, c.uid, text)
    c.user = await c.run(c.acc.user, c.uid)
    c.who = c.user["name"]
    await show_account(c)


async def make_link(c):
    code = await c.run(c.acc.create_link_code, c.uid)
    other = "Bale" if c.inc.platform == "telegram" else "Telegram"
    c.show(f"<b>Use {other} too</b>\nOpen this bot on {other} and send:\n<code>/link {code}</code>\n"
           "The code works once, for 10 minutes. The other chat then shows the same budgets as this one.\n"
           "<i>That chat must be new to the bot: an account that already has its own budgets cannot be merged.</i>",
           markup([[("Back", "acct")]]))


async def ask_delete_account(c):
    c.show("<b>Delete your account?</b>\nYour chat links go, and so does every budget you are the <b>only</b> member of. "
           "Budgets that other people use stay with them; if you are their only owner you must hand over ownership "
           "first. This cannot be undone. Tip: /export first.",
           markup([[("Delete my account", "acct:delyes", "danger"), ("Keep it", "acct")]]))


async def do_delete_account(c):
    await c.run(c.acc.delete_user, c.uid)
    c.ud.clear()
    c.skip_save = True
    c.eng.volatile.pop(c.uid, None)
    c.show("Your account was deleted. Send /start any time to begin again.")
    c.detach()


def can_edit(c):
    return can(c.role, "editor")
