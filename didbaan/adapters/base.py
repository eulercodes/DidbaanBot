"""Shared behaviour of every chat adapter: the "panel" (one message that is edited as the person taps) and carrying out
the actions the core returns. A concrete adapter implements the small `_send / _edit / _delete / ...` primitives."""
from __future__ import annotations

import logging

from didbaan.adapters import render
from didbaan.engine.core import Engine
from didbaan.engine.types import (
    Action,
    Caps,
    DeleteSource,
    DetachPanel,
    Document,
    Incoming,
    Keyboard,
    Photo,
    RefreshMenu,
    Send,
    Show,
    Strip,
    Typing,
)
from didbaan.util import fmt, today_j

log = logging.getLogger("didbaan.adapter")


class Unchanged(Exception):
    """An edit that would not change the message."""


class Gone(Exception):
    """The message cannot be edited any more (deleted, too old)."""


class PanelAdapter:
    caps = Caps()
    platform = "console"

    def __init__(self, engine: Engine):
        self.eng = engine
        self.acc = engine.acc

    # -- primitives a concrete adapter provides ----------------------------------------------------------------------
    async def _send(self, chat, text: str, kb: Keyboard | None, plain: bool = False):
        """Sends text (already in the platform's markup); returns the message ref."""
        raise NotImplementedError

    async def _edit(self, chat, ref, text: str, kb: Keyboard | None, plain: bool = False):
        raise NotImplementedError

    async def _delete(self, chat, ref):
        raise NotImplementedError

    async def _strip(self, chat, ref):
        raise NotImplementedError

    async def _photo(self, chat, png: bytes, caption: str, kb: Keyboard | None):
        raise NotImplementedError

    async def _document(self, chat, data: bytes, filename: str, caption: str):
        raise NotImplementedError

    async def _typing(self, chat, what: str):
        return None

    # -- text in the platform's markup -------------------------------------------------------------------------------------
    def fmt(self, text, limit=None):
        out = render.convert(text, self.caps.markup)
        return render.clip(out, limit or self.caps.max_text)

    def fallback(self, text, limit=None):
        return render.clip(render.plain(text), limit or self.caps.max_text)

    # -- panel bookkeeping lives in the identity's meta, so it survives restarts ----------------------------------------
    def _meta(self, ident):
        return ident.setdefault("meta", {})

    async def _remember(self, ident, **changes):
        ident["meta"] = await self._run(self.acc.set_identity_meta, ident["id"], **changes)

    async def _run(self, fn, *a, **kw):
        import asyncio
        return await asyncio.to_thread(fn, *a, **kw)

    # -- entry points --------------------------------------------------------------------------------------------------
    async def dispatch(self, inc: Incoming):
        """Handle one event end to end: ask the core, then carry out what it says."""
        ident_before = await self._run(self.acc.find_identity, inc.platform, inc.user)
        if ident_before and inc.kind == "callback" and inc.ref is not None and inc.ref_is_text:
            await self._remember(ident_before, panel=inc.ref)          # the tapped message is the panel from now on
        actions = await self.eng.handle(inc)
        ident = await self._run(self.acc.find_identity, inc.platform, inc.user)
        if ident is None:                                              # sign-up refused, or the account was just deleted
            ident = {"id": None, "chat_id": inc.chat, "meta": {}}
        await self.execute(ident, actions, inc)
        if self.eng.notices:
            await self.flush_notices()

    async def flush_notices(self):
        from didbaan.engine.jobs import Scheduler
        await Scheduler(self.eng, self.deliver).deliver_notices()

    async def deliver(self, ident, actions):
        """Messages the bot starts itself (reminders, notices). Only for identities of this platform."""
        ident = await self._run(self.acc.find_identity, ident["platform"], ident["external_id"]) or ident
        await self.execute(ident, actions, None)

    async def execute(self, ident, actions: list[Action], inc: Incoming | None):
        chat = ident["chat_id"] if ident else inc.chat
        for a in actions:
            try:
                await self._do(ident, chat, a, inc)
            except Exception:
                log.exception("action %s failed", type(a).__name__)

    # -- one action ----------------------------------------------------------------------------------------------------
    async def _do(self, ident, chat, a: Action, inc: Incoming | None):
        meta = ident.get("meta") or {}
        has_id = ident.get("id") is not None
        if isinstance(a, Show):
            await self._show(ident, chat, a)
        elif isinstance(a, Send):
            await self._send_safe(chat, a.text, a.kb)
        elif isinstance(a, Photo):
            cap = self.fmt(a.caption, self.caps.max_caption)
            try:
                await self._photo(chat, a.png, cap, a.kb)
            except Exception:
                log.exception("photo failed; sending its caption as text")
                await self._send_safe(chat, a.caption, a.kb)
            if has_id:
                await self._remember(ident, panel=None)
        elif isinstance(a, Document):
            await self._document(chat, a.data, a.filename, self.fmt(a.caption, self.caps.max_caption))
            if has_id:
                await self._remember(ident, panel=None)
        elif isinstance(a, Typing):
            await self._typing(chat, a.what)
        elif isinstance(a, DeleteSource):
            if inc is not None and inc.kind != "callback" and inc.ref is not None and self.caps.delete:
                try:
                    await self._delete(chat, inc.ref)
                except Exception:
                    pass
        elif isinstance(a, Strip):
            if a.ref is not None:
                try:
                    await self._strip(chat, a.ref)
                except Exception:
                    pass
        elif isinstance(a, DetachPanel):
            if has_id:
                await self._remember(ident, panel=None)
        elif isinstance(a, RefreshMenu):
            await self._refresh_menu(ident, chat, a)
        del meta

    async def _send_safe(self, chat, text, kb):
        try:
            return await self._send(chat, self.fmt(text), kb)
        except Exception as e:
            log.info("formatted send failed (%s); sending plain text", e)
            return await self._send(chat, self.fallback(text), kb, plain=True)

    async def _show(self, ident, chat, a: Show):
        has_id = ident.get("id") is not None
        meta = ident.get("meta") or {}
        panel = meta.get("panel")
        menu = meta.get("menu")
        if panel is not None and not a.new and self.caps.edit:
            try:
                await self._edit(chat, panel, self.fmt(a.text), a.kb)
            except Unchanged:
                pass
            except Gone:
                panel = None
            except Exception as e:
                log.info("edit failed (%s); sending a new message", e)
                try:
                    await self._edit(chat, panel, self.fallback(a.text), a.kb, plain=True)
                except Unchanged:
                    pass
                except Exception:
                    panel = None
            if panel is not None:
                if has_id:
                    await self._track_menu(ident, panel, a.menu, menu)
                return
        if panel is not None and a.new:
            try:
                await self._strip(chat, panel)                 # the old card stays, but its buttons stop working
            except Exception:
                pass
        ref = await self._send_safe(chat, a.text, a.kb)
        if has_id and ref is not None:
            await self._remember(ident, panel=ref)
            ident["meta"]["panel"] = ref
            await self._track_menu(ident, ref, a.menu, menu)

    async def _track_menu(self, ident, ref, is_menu, menu):
        if is_menu:
            await self._remember(ident, menu={"id": ref, "date": fmt(today_j())})
        elif menu and menu.get("id") == ref:
            await self._remember(ident, menu=None)             # that message became something else: stop refreshing it

    async def _refresh_menu(self, ident, chat, a: RefreshMenu):
        menu = (ident.get("meta") or {}).get("menu")
        if not menu:
            return
        try:
            await self._edit(chat, menu["id"], self.fmt(a.text), a.kb)
        except Unchanged:
            pass
        except Gone:
            await self._remember(ident, menu=None)
            return
        except Exception as e:
            log.warning("menu refresh failed: %s", e)
            return
        await self._remember(ident, menu={"id": menu["id"], "date": fmt(today_j())})
