"""The platform-neutral heart of the bot.

An adapter turns whatever its chat app sends into an `Incoming` and calls `Engine.handle`. The engine returns a list
of actions (show this, send that picture, delete that message) which the adapter carries out. The engine never
imports a chat library and keeps no conversation state in memory: where a person is in a form lives in the database,
so any process can serve their next message.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import defaultdict, deque

from didbaan import config
from didbaan.accounts import AccountError, Accounts, can
from didbaan.db import Database
from didbaan.engine.types import (
    Action,
    DeleteSource,
    DetachPanel,
    Document,
    Incoming,
    Keyboard,
    Photo,
    Send,
    Show,
    Strip,
    Typing,
)
from didbaan.store import StoreError, WorkspaceStore
from didbaan.util import esc, fit, set_timezone

log = logging.getLogger("didbaan.engine")

SESSION_VOLATILE = ("bulk",)          # kept in memory only: an upload can be megabytes


class Ctx:
    """Everything one event needs. Handlers call `c.show(...)` and friends; nothing is sent until they return."""

    def __init__(self, eng: Engine, inc: Incoming, user: dict, ident: dict, ws: dict | None, ud: dict):
        self.eng, self.inc, self.user, self.ident, self.ws, self.ud = eng, inc, user, ident, ws, ud
        self.uid = user["id"]
        self.who = user["name"] or "friend"
        self.actions: list[Action] = []
        self.force_new = False
        self.store = WorkspaceStore(eng.db, ws["id"]) if ws else None
        self._shared = None
        self.skip_save = False

    # -- who and what -------------------------------------------------------------------------------------------------
    @property
    def role(self):
        return self.ws["role"] if self.ws else None

    @property
    def acc(self) -> Accounts:
        return self.eng.acc

    @property
    def shared(self) -> bool:
        """Does more than one person use this budget (so entries are worth signing)?"""
        if self._shared is None:
            self._shared = bool(self.ws) and len(self.acc.members(self.ws["id"])) > 1
        return self._shared

    @property
    def width(self):
        return self.user["settings"].get("width", config.MSG_WIDTH)

    @property
    def vol(self) -> dict:
        return self.eng.volatile.setdefault(self.uid, {})

    async def run(self, fn, *args, **kw):
        return await asyncio.to_thread(fn, *args, **kw)

    def need(self, role="editor") -> bool:
        """True when the person may do this. Otherwise tells them, and the handler should return."""
        if self.ws is None:
            self.show("You are not in a budget yet.", self.eng.kb_start())
            return False
        if not can(self.role, role):
            what = "view" if role == "editor" else "manage"
            self.show(f"You can only {what} this budget"
                      + (" (view-only access)." if role == "editor" else " as an owner."),
                      self.eng.kb_menu(self.role))
            return False
        return True

    # -- what to tell the platform --------------------------------------------------------------------------------------
    def _fit(self, text):
        return fit(text, self.width) if self.inc.caps.ruler else text

    def show(self, text, kb: Keyboard | None = None, new=False, menu=False):
        new = self.force_new or new                       # a typed /command never rewrites an older message
        self.force_new = False
        self.actions.append(Show(self._fit(text), kb, new, menu))

    def send(self, text, kb: Keyboard | None = None):
        self.actions.append(Send(self._fit(text), kb))

    def photo(self, png, caption="", kb=None):
        self.actions.append(Photo(png, caption, kb))

    def document(self, data, filename, caption=""):
        self.actions.append(Document(data, filename, caption))

    def typing(self, what="typing"):
        self.actions.append(Typing(what))

    def delete_source(self):
        self.actions.append(DeleteSource())

    def strip(self, ref):
        self.actions.append(Strip(ref))

    def detach(self):
        self.actions.append(DetachPanel())

    # -- the menu ---------------------------------------------------------------------------------------------------------
    async def menu(self, note=None, new=False):
        from didbaan.engine import screens
        await screens.show_menu(self, note, new)

    def clear_modes(self):
        """Leaving what a person was doing: an open form, a search, a bulk update, queued bank messages."""
        for k in ("flow", "await", "sms_queue", "sms_batch", "sms_ctx", "onb"):
            self.ud.pop(k, None)
        self.eng.volatile.get(self.uid, {}).pop("bulk", None)


class Engine:
    def __init__(self, db: Database):
        self.db = db
        self.acc = Accounts(db)
        self.volatile: dict[int, dict] = {}
        self.chart_lock = threading.Lock()
        self.status_cache: dict[int, tuple[float, str]] = {}
        self.fc_cache: dict[int, tuple[float, dict]] = {}
        self.platforms: dict[str, dict] = {}                  # name -> {"username": ..., "link": callable(code) -> url}
        self._locks: dict[int, asyncio.Lock] = {}
        self._recent: dict[tuple, deque] = defaultdict(deque)
        self._warned: dict[tuple, float] = {}
        self.notices: list[dict] = []                         # messages for OTHER people, delivered by jobs.deliver_notices

    # -- tiny helpers handlers share --------------------------------------------------------------------------------
    def kb_menu(self, role=None):
        from didbaan.engine import ui
        return ui.menu_markup(role)

    def kb_start(self):
        from didbaan.engine import ui
        return ui.markup([[("Start a budget", "onb:new", "primary"), ("I have an invite code", "onb:join")]])

    def forget_status(self, ws_id):
        self.status_cache.pop(ws_id, None)
        self.fc_cache.pop(ws_id, None)

    def queue_notice(self, workspace_id, text, only_owners=False, skip_user=None, to=None):
        """A message for other people. `to` = recipients already resolved (needed when the budget is about to go away)."""
        self.notices.append({"ws": workspace_id, "text": text, "owners": only_owners, "skip": skip_user, "to": to})

    def invite_link(self, platform, code):
        info = self.platforms.get(platform) or {}
        link = info.get("link")
        return link(code) if link else None

    # -- rate limit (memory only; a person who floods the bot is told once and ignored) --------------------------------
    def _throttle(self, key):
        limit = config.RATE_PER_MINUTE
        if not limit:
            return True
        now = time.monotonic()
        q = self._recent[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    # -- the one entry point ------------------------------------------------------------------------------------------
    async def handle(self, inc: Incoming) -> list[Action]:
        key = (inc.platform, inc.user)
        if not self._throttle(key):
            if time.monotonic() - self._warned.get(key, 0) > 30:
                self._warned[key] = time.monotonic()
                return [Send("You are sending messages very fast. Please slow down a little.")]
            return []
        try:
            return await self._handle(inc)
        except Exception:
            log.exception("handler failed")
            return [Send("Something went wrong. It was logged. Send /start to continue.")]

    async def _handle(self, inc: Incoming) -> list[Action]:
        acc = self.acc
        ident = await asyncio.to_thread(acc.find_identity, inc.platform, inc.user)
        if ident is None:
            ident, early = await self._first_contact(inc)
            if ident is None:
                return early
        user = await asyncio.to_thread(acc.user, ident["user_id"])
        if user is None or user.get("disabled"):
            return [Send("This account is switched off.")]
        lock = self._locks.setdefault(user["id"], asyncio.Lock())
        async with lock:
            await asyncio.to_thread(acc.touch, ident["id"], inc.name)
            ws = await asyncio.to_thread(acc.current, user["id"])
            if ws:
                set_timezone(ws["timezone"])
            ud = await asyncio.to_thread(acc.load_session, user["id"])
            before = repr(ud)                                 # BEFORE any handler touches it, to know whether to save
            c = Ctx(self, inc, user, ident, ws, ud)
            if inc.kind == "command":                         # a typed command answers in a NEW message
                c.force_new = True
                c.clear_modes()
            elif inc.kind == "callback":
                c.ud.pop("await", None)
                if not inc.data.startswith("bk:"):
                    self.volatile.get(c.uid, {}).pop("bulk", None)
            try:
                from didbaan.engine import router
                await router.route(c)
            except (StoreError, AccountError) as e:
                log.info("refused: %s", e)
                await self._safe_menu(c, esc(str(e)))
            except (ValueError, IndexError, KeyError, TypeError) as e:
                if inc.kind != "callback":
                    raise
                log.info("stale or malformed button %r: %r", inc.data, e)
                await self._safe_menu(c, "That button is no longer active.")
            except Exception:
                log.exception("handler failed for user %s", c.uid)
                await self._safe_menu(c, "Something went wrong. It was logged.")
            if repr(c.ud) != before and not c.skip_save:
                await asyncio.to_thread(acc.save_session, user["id"], c.ud)
            return c.actions

    async def _safe_menu(self, c: Ctx, note):
        try:
            c.ud.pop("flow", None)
            ws = await asyncio.to_thread(self.acc.current, c.uid)
            c.ws = ws
            c.store = WorkspaceStore(self.db, ws["id"]) if ws else None
            if ws:
                await c.menu(note)
            else:
                c.show(note, self.kb_start())
        except Exception:
            log.exception("could not even show the menu")
            c.send(note)

    # -- a message from somebody the bot does not know yet ---------------------------------------------------------------
    async def _first_contact(self, inc: Incoming):
        """Decides whether this person may sign up. Returns (identity dict, None) or (None, actions)."""
        acc = self.acc
        code = ""
        if inc.kind == "command" and inc.command in ("start", "join") and inc.args:
            code = inc.args[0]
        elif inc.kind == "text":
            code = inc.text.strip()
        allowed_ids = config.ALLOWED if inc.platform == "telegram" else config.ALLOWED_BALE
        listed = inc.user.isdigit() and int(inc.user) in allowed_ids
        mode = config.SIGNUP_MODE
        if inc.kind == "command" and inc.command == "link" and inc.args:      # attach this chat to an existing person
            if not await asyncio.to_thread(acc.rate_hit, f"link:{inc.platform}:{inc.user}", 6, 3600):
                return None, [Send("Too many tries. Please wait a while and try again.")]
            try:
                await asyncio.to_thread(acc.link_identity, inc.platform, inc.user, inc.chat, inc.name, inc.args[0])
            except AccountError as e:
                return None, [Send(str(e))]
            return None, [Send("Linked. This chat now shows the same budgets as your other app. Send /start to open them.")]
        if inc.kind == "command" and inc.command == "whoami":
            return None, [Send(f"Your {inc.platform} id is {inc.user}.")]
        if mode == "closed" and not listed:
            return None, [Send(f"This bot is private. Your {inc.platform} id is {inc.user}; give it to the person who "
                               "runs the bot if you should have access.")]
        if not acc.rate_peek(f"first:{inc.platform}:{inc.user}", 8, 3600):
            return None, [Send("Too many tries. Please wait a while and try again.")]
        if mode == "invite" and not listed:
            if not code or await asyncio.to_thread(acc.invite_preview, code) is None:
                if code:
                    await asyncio.to_thread(acc.rate_hit, f"first:{inc.platform}:{inc.user}", 8, 3600)
                return None, [Send("This bot is invite-only. Send /join followed by the invite code you were given, "
                                   "for example /join ABCD-EFGH." + (" That code is not valid or has expired."
                                                                    if code else ""))]
        user, ident = await asyncio.to_thread(acc.sign_up, inc.platform, inc.user, inc.chat, inc.name or "friend")
        return ident, None
