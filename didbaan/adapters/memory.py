"""An in-memory chat app. It is what the tests talk to, and what the terminal adapter is built on: a real adapter with
no network, so the whole bot (accounts, panels, buttons, files) can be driven end to end."""
from __future__ import annotations

import io
import shlex
from dataclasses import dataclass, field

from didbaan.adapters import render
from didbaan.adapters.base import Gone, PanelAdapter, Unchanged
from didbaan.engine.types import Caps, FileInfo, Incoming, Keyboard


@dataclass
class Msg:
    id: int
    kind: str                       # bot | user | photo | doc
    html: str = ""
    kb: Keyboard | None = None
    sender: str = "bot"
    deleted: bool = False
    stripped: bool = False
    data: bytes = b""
    filename: str = ""
    edits: int = 0

    @property
    def text(self):
        return render.plain(self.html)


@dataclass
class Chat:
    msgs: list[Msg] = field(default_factory=list)
    typing: list[str] = field(default_factory=list)


class MemoryChat(PanelAdapter):
    def __init__(self, engine, platform="telegram", caps: Caps | None = None):
        super().__init__(engine)
        self.platform = platform
        self.caps = caps or Caps(name=platform, markup="html", ruler=False)
        self.chats: dict[str, Chat] = {}
        self._id = 0

    def chat(self, chat_id) -> Chat:
        return self.chats.setdefault(str(chat_id), Chat())

    def _next(self):
        self._id += 1
        return self._id

    def _find(self, chat, ref):
        return next((m for m in self.chat(chat).msgs if m.id == ref), None)

    async def _send(self, chat, text, kb, plain=False):
        m = Msg(self._next(), "bot", text, kb)
        self.chat(chat).msgs.append(m)
        return m.id

    async def _edit(self, chat, ref, text, kb, plain=False):
        m = self._find(chat, ref)
        if m is None or m.deleted or m.kind != "bot":
            raise Gone()
        if m.html == text and m.kb == kb:
            raise Unchanged()
        m.html, m.kb, m.stripped = text, kb, False
        m.edits += 1

    async def _delete(self, chat, ref):
        m = self._find(chat, ref)
        if m:
            m.deleted = True

    async def _strip(self, chat, ref):
        m = self._find(chat, ref)
        if m:
            m.kb, m.stripped = None, True

    async def _photo(self, chat, png, caption, kb):
        self.chat(chat).msgs.append(Msg(self._next(), "photo", caption, kb, data=png))

    async def _document(self, chat, data, filename, caption):
        self.chat(chat).msgs.append(Msg(self._next(), "doc", caption, None, data=data, filename=filename))

    async def _typing(self, chat, what):
        self.chat(chat).typing.append(what)

    def client(self, user, name="Ada"):
        return Client(self, str(user), name)


class Client:
    """One person at the other end of a MemoryChat."""

    def __init__(self, adapter: MemoryChat, user: str, name: str):
        self.a, self.user, self.name = adapter, user, name

    @property
    def chat(self) -> Chat:
        return self.a.chat(self.user)

    def _inc(self, **kw) -> Incoming:
        return Incoming(platform=self.a.platform, user=self.user, chat=self.user, name=self.name, caps=self.a.caps, **kw)

    def _user_msg(self, html="", **kw):
        m = Msg(self.a._next(), "user", html, sender=self.user, **kw)
        self.chat.msgs.append(m)
        return m

    # -- what the person does ---------------------------------------------------------------------------------------
    async def say(self, text):
        m = self._user_msg(text)
        if text.startswith("/"):
            parts = text[1:].split(None, 1)
            cmd = parts[0].split("@")[0].lower()
            args = parts[1].split() if len(parts) > 1 else []
            await self.a.dispatch(self._inc(kind="command", text=text, command=cmd, args=args, ref=m.id))
        else:
            await self.a.dispatch(self._inc(kind="text", text=text, ref=m.id))
        return self

    async def upload(self, filename, data: bytes):
        m = self._user_msg(filename, filename=filename, data=data)

        async def load():
            return data
        await self.a.dispatch(self._inc(kind="file", ref=m.id, file=FileInfo(filename, len(data), load)))
        return self

    async def tap(self, which):
        """Press a button of the newest message that has it: match on its label (exact, then contains) or its data."""
        for m in reversed(self.chat.msgs):
            if m.kind == "user" or m.deleted or not m.kb:
                continue
            for row in m.kb:
                for b in row:
                    if which in (b.text, b.data):
                        return await self._press(m, b)
        for m in reversed(self.chat.msgs):
            if m.kind == "user" or m.deleted or not m.kb:
                continue
            for row in m.kb:
                for b in row:
                    if which.lower() in b.text.lower():
                        return await self._press(m, b)
        raise AssertionError(f"no button {which!r} on screen; buttons: {self.buttons()}")

    async def _press(self, m, b):
        await self.a.dispatch(self._inc(kind="callback", data=b.data, ref=m.id, ref_is_text=m.kind == "bot"))
        return self

    # -- what the person sees -----------------------------------------------------------------------------------------
    @property
    def bot_msgs(self):
        return [m for m in self.chat.msgs if m.kind != "user" and not m.deleted]

    @property
    def last(self) -> Msg:
        return self.bot_msgs[-1]

    @property
    def screen(self) -> str:
        return self.last.text

    def buttons(self):
        m = next((m for m in reversed(self.chat.msgs) if m.kind == "bot" and not m.deleted and m.kb), None)
        return [(b.text, b.data) for row in (m.kb if m else []) for b in row]

    def files(self):
        return [m for m in self.chat.msgs if m.kind == "doc" and not m.deleted]

    def photos(self):
        return [m for m in self.chat.msgs if m.kind == "photo" and not m.deleted]


def split_args(line):
    try:
        return shlex.split(line)
    except ValueError:
        return line.split()


__all__ = ["MemoryChat", "Client", "split_args", "io"]
