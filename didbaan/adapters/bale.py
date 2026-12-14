"""Bale (Bale Messenger). EXPERIMENTAL: written against the Bot API that Bale documents as Telegram-like, and tested here
only against a stand-in HTTP server, not against Bale itself. Text goes out as Markdown, which Bale renders."""
from __future__ import annotations

import asyncio
import logging

import httpx

from didbaan import config
from didbaan.adapters.base import Gone, PanelAdapter, Unchanged
from didbaan.engine.core import Engine
from didbaan.engine.types import Caps, FileInfo, Incoming, Keyboard

log = logging.getLogger("didbaan.bale")


class BaleError(Exception):
    def __init__(self, code, description):
        super().__init__(f"{code}: {description}")
        self.code, self.description = code, description


def to_markup(kb: Keyboard | None):
    if not kb:
        return None
    return {"inline_keyboard": [[{"text": b.text, "callback_data": b.data} for b in row] for row in kb]}


class BaleAdapter(PanelAdapter):
    platform = "bale"
    caps = Caps(name="bale", markup="markdown", ruler=False, max_text=4096, max_caption=1024)

    def __init__(self, engine: Engine, token: str, api: str | None = None, client: httpx.AsyncClient | None = None):
        super().__init__(engine)
        self.token = token
        self.base = f"{(api or config.BALE_API).rstrip('/')}/bot{token}/"
        self.file_base = f"{(api or config.BALE_API).rstrip('/')}/file/bot{token}/"
        self.http = client or httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=15.0))
        self._task: asyncio.Task | None = None
        self._stop = False
        self.offset = 0

    # -- the HTTP API ------------------------------------------------------------------------------------------------
    async def call(self, method, files=None, **params):
        params = {k: v for k, v in params.items() if v is not None}
        if files:
            r = await self.http.post(self.base + method, data={k: str(v) for k, v in params.items()}, files=files)
        else:
            r = await self.http.post(self.base + method, json=params)
        try:
            body = r.json()
        except Exception:
            raise BaleError(r.status_code, r.text[:200])
        if not body.get("ok"):
            raise BaleError(body.get("error_code", r.status_code), body.get("description", ""))
        return body.get("result")

    # -- lifecycle ---------------------------------------------------------------------------------------------------
    async def start(self):
        me = await self.call("getMe")
        username = (me or {}).get("username")
        self.eng.platforms["bale"] = {"username": username, "link": None}
        self._stop = False
        self._task = asyncio.create_task(self._poll(), name="bale-poll")
        log.info("Bale bot %s is running (experimental)", username)

    async def stop(self):
        self._stop = True
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        await self.http.aclose()

    async def _poll(self):
        backoff = 1
        while not self._stop:
            try:
                updates = await self.call("getUpdates", offset=self.offset, timeout=25,
                                          allowed_updates=["message", "callback_query"])
                backoff = 1
                for u in updates or []:
                    self.offset = max(self.offset, u["update_id"] + 1)
                    asyncio.create_task(self._handle_update(u))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("Bale polling failed (%s); retrying in %ss", e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    # -- updates -> Incoming -------------------------------------------------------------------------------------------
    def _incoming(self, u) -> Incoming | None:
        if "callback_query" in u:
            q = u["callback_query"]
            m = q.get("message") or {}
            if not m:
                return None
            frm = q["from"]
            asyncio.create_task(self._answer(q["id"]))
            return Incoming(platform="bale", user=str(frm["id"]), chat=str(m["chat"]["id"]), name=_name(frm),
                            kind="callback", data=q.get("data", ""), ref=m["message_id"],
                            ref_is_text="text" in m, caps=self.caps)
        m = u.get("message")
        if not m or m.get("chat", {}).get("type", "private") != "private":
            return None
        frm = m.get("from") or {}
        base = dict(platform="bale", user=str(frm.get("id", m["chat"]["id"])), chat=str(m["chat"]["id"]),
                    name=_name(frm), ref=m["message_id"], caps=self.caps)
        if "document" in m:
            d = m["document"]

            async def load(fid=d["file_id"]):
                info = await self.call("getFile", file_id=fid)
                r = await self.http.get(self.file_base + info["file_path"])
                r.raise_for_status()
                return r.content
            return Incoming(kind="file", file=FileInfo(d.get("file_name", ""), d.get("file_size", 0), load), **base)
        text = m.get("text")
        if not text:
            return None
        if text.startswith("/"):
            head, *rest = text.split(None, 1)
            return Incoming(kind="command", text=text, command=head[1:].split("@")[0].lower(),
                            args=rest[0].split() if rest else [], **base)
        return Incoming(kind="text", text=text, **base)

    async def _answer(self, qid):
        try:
            await self.call("answerCallbackQuery", callback_query_id=qid)
        except Exception:
            pass

    async def _handle_update(self, u):
        try:
            inc = self._incoming(u)
            if inc is not None:
                await self.dispatch(inc)
        except Exception:
            log.exception("Bale update failed")

    # -- primitives ----------------------------------------------------------------------------------------------------
    async def _send(self, chat, text, kb, plain=False):
        r = await self.call("sendMessage", chat_id=chat, text=text, reply_markup=to_markup(kb))
        return r["message_id"]

    async def _edit(self, chat, ref, text, kb, plain=False):
        try:
            await self.call("editMessageText", chat_id=chat, message_id=ref, text=text, reply_markup=to_markup(kb))
        except BaleError as e:
            d = e.description.lower()
            if "not modified" in d:
                raise Unchanged()
            if "not found" in d or "can't be edited" in d or e.code in (400, 404):
                raise Gone()
            raise

    async def _delete(self, chat, ref):
        await self.call("deleteMessage", chat_id=chat, message_id=ref)

    async def _strip(self, chat, ref):
        await self.call("editMessageReplyMarkup", chat_id=chat, message_id=ref, reply_markup={"inline_keyboard": []})

    async def _photo(self, chat, png, caption, kb):
        await self.call("sendPhoto", files={"photo": ("chart.png", png, "image/png")}, chat_id=chat, caption=caption,
                        reply_markup=_json(to_markup(kb)))

    async def _document(self, chat, data, filename, caption):
        await self.call("sendDocument", files={"document": (filename, data)}, chat_id=chat, caption=caption)

    async def _typing(self, chat, what):
        try:
            await self.call("sendChatAction", chat_id=chat, action="upload_photo" if what == "photo" else "typing")
        except Exception:
            pass


def _name(frm):
    return " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or frm.get("username", "")


def _json(v):
    import json
    return None if v is None else json.dumps(v)
