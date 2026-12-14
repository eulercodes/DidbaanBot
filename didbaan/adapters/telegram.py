"""Telegram, through python-telegram-bot. Turns updates into `Incoming` and carries out the core's actions."""
from __future__ import annotations

import io
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from didbaan.adapters.base import Gone, PanelAdapter, Unchanged
from didbaan.engine.core import Engine
from didbaan.engine.types import Caps, FileInfo, Incoming, Keyboard

log = logging.getLogger("didbaan.telegram")


def to_markup(kb: Keyboard | None):
    if not kb:
        return None
    return InlineKeyboardMarkup([[InlineKeyboardButton(b.text, callback_data=b.data, **({"style": b.style} if b.style else {}))
                                  for b in row] for row in kb])


class TelegramAdapter(PanelAdapter):
    platform = "telegram"
    caps = Caps(name="telegram", markup="html", ruler=True, max_text=4096, max_caption=1024)

    def __init__(self, engine: Engine, token: str):
        super().__init__(engine)
        self.token = token
        self.app = Application.builder().token(token).concurrent_updates(True).build()
        self.app.add_handler(MessageHandler(filters.COMMAND, self.on_command))
        self.app.add_handler(CallbackQueryHandler(self.on_callback))
        self.app.add_handler(MessageHandler(filters.Document.ALL, self.on_document))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text))
        self.app.add_error_handler(self.on_error)

    @property
    def bot(self):
        return self.app.bot

    # -- lifecycle ---------------------------------------------------------------------------------------------------
    async def start(self):
        await self.app.initialize()
        me = await self.bot.get_me()
        self.eng.platforms["telegram"] = {"username": me.username,
                                          "link": lambda code: f"https://t.me/{me.username}?start={code.replace('-', '-')}"}
        await self.app.start()
        await self.app.updater.start_polling(allowed_updates=["message", "callback_query"], drop_pending_updates=False)
        log.info("Telegram bot @%s is running", me.username)

    async def stop(self):
        if self.app.updater and self.app.updater.running:
            await self.app.updater.stop()
        if self.app.running:
            await self.app.stop()
        await self.app.shutdown()

    # -- updates -> Incoming -----------------------------------------------------------------------------------------
    def _base(self, update: Update, **kw) -> Incoming:
        u, chat = update.effective_user, update.effective_chat
        return Incoming(platform="telegram", user=str(u.id), chat=str(chat.id), name=u.full_name or u.first_name or "",
                        caps=self.caps, **kw)

    async def on_command(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        m = update.effective_message
        if update.effective_chat.type != "private" or m is None or not m.text:
            return
        head, *rest = m.text.split(None, 1)
        cmd = head[1:].split("@")[0].lower()
        args = rest[0].split() if rest else []
        await self.dispatch(self._base(update, kind="command", text=m.text, command=cmd, args=args, ref=m.message_id))

    async def on_text(self, update: Update, ctx):
        m = update.effective_message
        if update.effective_chat.type != "private":
            return
        await self.dispatch(self._base(update, kind="text", text=m.text, ref=m.message_id))

    async def on_callback(self, update: Update, ctx):
        q = update.callback_query
        try:
            await q.answer()
        except Exception:
            pass
        if q.message is None or update.effective_chat is None:
            return
        await self.dispatch(self._base(update, kind="callback", data=q.data or "", ref=q.message.message_id,
                                       ref_is_text=bool(getattr(q.message, "text", None))))

    async def on_document(self, update: Update, ctx):
        m = update.effective_message
        d = m.document
        if update.effective_chat.type != "private" or d is None:
            return

        async def load():
            f = await d.get_file()
            return bytes(await f.download_as_bytearray())
        await self.dispatch(self._base(update, kind="file", ref=m.message_id,
                                       file=FileInfo(d.file_name or "", d.file_size or 0, load)))

    async def on_error(self, update, ctx):
        log.error("Unhandled error", exc_info=ctx.error)

    # -- primitives ----------------------------------------------------------------------------------------------------
    async def _send(self, chat, text, kb, plain=False):
        m = await self.bot.send_message(int(chat), text, parse_mode=None if plain else ParseMode.HTML,
                                        reply_markup=to_markup(kb))
        return m.message_id

    async def _edit(self, chat, ref, text, kb, plain=False):
        try:
            await self.bot.edit_message_text(text, chat_id=int(chat), message_id=ref,
                                             parse_mode=None if plain else ParseMode.HTML, reply_markup=to_markup(kb))
        except BadRequest as e:
            msg = str(e).lower()
            if "not modified" in msg:
                raise Unchanged()
            if "not found" in msg or "can't be edited" in msg or "can not be edited" in msg:
                raise Gone()
            raise

    async def _delete(self, chat, ref):
        await self.bot.delete_message(int(chat), ref)

    async def _strip(self, chat, ref):
        try:
            await self.bot.edit_message_reply_markup(int(chat), ref, reply_markup=None)
        except BadRequest as e:
            if "not modified" not in str(e).lower():
                raise

    async def _photo(self, chat, png, caption, kb):
        await self.bot.send_photo(int(chat), png, caption=caption, parse_mode=ParseMode.HTML, reply_markup=to_markup(kb))

    async def _document(self, chat, data, filename, caption):
        await self.bot.send_document(int(chat), io.BytesIO(data), filename=filename, caption=caption,
                                     parse_mode=ParseMode.HTML)

    async def _typing(self, chat, what):
        await self.bot.send_chat_action(int(chat), ChatAction.UPLOAD_PHOTO if what == "photo" else ChatAction.TYPING)

    async def _send_safe(self, chat, text, kb):
        try:
            return await super()._send_safe(chat, text, kb)
        except RetryAfter as e:
            log.warning("Telegram flood wait %ss", e.retry_after)
            raise
        except Forbidden:
            log.info("chat %s blocked the bot", chat)
            return None
