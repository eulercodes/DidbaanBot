"""The Telegram and Bale adapters against stand-ins for the chat services, and the text renderers."""
import json
from types import SimpleNamespace

import httpx
import pytest
from telegram import Bot, Update
from telegram.error import BadRequest

from didbaan.adapters import render
from didbaan.adapters.bale import BaleAdapter
from didbaan.adapters.telegram import TelegramAdapter
from didbaan.engine.core import Engine


# -- rendering -----------------------------------------------------------------------------------------------------------------
def test_markdown_rendering_escapes_and_keeps_emphasis():
    out = render.convert("<b>Food</b> a*b_c <i>x</i> <code>1_2</code>\n<pre>a*b</pre>", "markdown")
    assert out.startswith("*Food* a\\*b\\_c _x_ `1_2`") and "```\na*b\n```" in out


def test_plain_rendering_strips_tags_and_keeps_entities():
    assert render.plain("<b>5 &lt; 6</b> &amp; <blockquote>q</blockquote>") == "5 < 6 & q"


def test_clip_does_not_cut_in_the_middle_of_a_tag_line():
    text = "\n".join(f"<b>line {i}</b>" for i in range(500))
    out = render.clip(text, 400)
    assert len(out) <= 400 and out.endswith("…") and out.rsplit("\n", 2)[-2].endswith("</b>")


# -- Telegram --------------------------------------------------------------------------------------------------------------------
class FakeTelegram:
    """What the Telegram Bot API would do, recorded."""

    def __init__(self):
        self.calls, self.next, self.fail_html = [], 100, False
        self.edit_error = None

    async def send_message(self, chat_id, text, parse_mode=None, reply_markup=None):
        if self.fail_html and parse_mode:
            raise BadRequest("Can't parse entities")
        self.next += 1
        self.calls.append(("send", chat_id, text, parse_mode, reply_markup))
        return SimpleNamespace(message_id=self.next)

    async def edit_message_text(self, text, chat_id, message_id, parse_mode=None, reply_markup=None):
        if self.edit_error:
            raise BadRequest(self.edit_error)
        self.calls.append(("edit", chat_id, message_id, text, parse_mode, reply_markup))

    async def edit_message_reply_markup(self, chat_id, message_id, reply_markup=None):
        self.calls.append(("strip", chat_id, message_id))

    async def delete_message(self, chat_id, message_id):
        self.calls.append(("delete", chat_id, message_id))

    async def send_photo(self, chat_id, photo, caption=None, parse_mode=None, reply_markup=None):
        self.calls.append(("photo", chat_id, len(photo), caption))

    async def send_document(self, chat_id, document, filename=None, caption=None, parse_mode=None):
        self.calls.append(("doc", chat_id, filename))

    async def send_chat_action(self, chat_id, action):
        self.calls.append(("typing", chat_id))

    async def get_file(self):
        raise NotImplementedError


class StubBot(Bot):
    async def answer_callback_query(self, *a, **k):
        return True


def tg(db):
    eng = Engine(db)
    a = TelegramAdapter(eng, "123:abc")
    fake = FakeTelegram()
    a.app = SimpleNamespace(bot=fake)
    return eng, a, fake, StubBot("123:abc")


def update(bot, **kw):
    base = {"update_id": 1}
    if "callback" in kw:
        base["callback_query"] = {"id": "q", "chat_instance": "x", "from": {"id": 5, "is_bot": False, "first_name": "Ada"},
                                  "data": kw["callback"], "message": {"message_id": kw["mid"], "date": 0,
                                  "chat": {"id": 5, "type": "private"}, "text": "t"}}
    else:
        base["message"] = {"message_id": kw.get("mid", 1), "date": 0, "chat": {"id": kw.get("chat", 5), "type": kw.get("type", "private")},
                           "from": {"id": 5, "is_bot": False, "first_name": "Ada", "last_name": "L"}, "text": kw["text"]}
        if kw["text"].startswith("/"):
            base["message"]["entities"] = [{"type": "bot_command", "offset": 0, "length": len(kw["text"].split()[0])}]
    return Update.de_json(base, bot)


async def test_telegram_start_sends_html_with_inline_buttons(db):
    eng, a, fake, bot = tg(db)
    await a.on_command(update(bot, text="/start"), None)
    kind, chat, text, mode, kb = fake.calls[0]
    assert kind == "send" and chat == 5 and mode == "HTML" and "Welcome to Didbaan" in text
    first = kb.inline_keyboard[0][0]
    assert first.text == "Just me" and first.callback_data == "onb:kind:personal"


async def test_telegram_button_tap_edits_the_same_message(db):
    eng, a, fake, bot = tg(db)
    await a.on_command(update(bot, text="/start"), None)
    mid = 101
    q = update(bot, callback="onb:kind:personal", mid=mid)
    await a.on_callback(q, None)
    edits = [c for c in fake.calls if c[0] == "edit"]
    assert edits and edits[0][2] == mid and "What should it be called" in edits[0][3]


async def test_telegram_typed_answer_is_deleted_and_not_modified_is_ignored(db):
    eng, a, fake, bot = tg(db)
    await a.on_command(update(bot, text="/start"), None)
    q = update(bot, callback="onb:kind:personal", mid=101)
    await a.on_callback(q, None)
    fake.edit_error = "Bad Request: message is not modified"
    await a.on_text(update(bot, text="Home", mid=7), None)
    assert ("delete", 5, 7) in fake.calls
    assert not any(c[0] == "send" and "Home" in c[2] for c in fake.calls[2:])


async def test_telegram_falls_back_to_plain_text_when_html_is_rejected(db):
    eng, a, fake, bot = tg(db)
    fake.fail_html = True
    await a.on_command(update(bot, text="/start"), None)
    kind, chat, text, mode, kb = fake.calls[0]
    assert mode is None and "<b>" not in text and "Welcome to Didbaan" in text


async def test_telegram_ignores_groups(db):
    eng, a, fake, bot = tg(db)
    await a.on_command(update(bot, text="/start", type="group", chat=-100), None)
    await a.on_text(update(bot, text="hi", type="supergroup", chat=-100), None)
    assert fake.calls == []


async def test_telegram_strips_bot_name_from_commands(db):
    eng, a, fake, bot = tg(db)
    await a.on_command(update(bot, text="/start@DidbaanBot"), None)
    assert fake.calls and "Welcome" in fake.calls[0][2]


async def test_telegram_ruler_makes_messages_a_set_width(db):
    eng, a, fake, bot = tg(db)
    await a.on_command(update(bot, text="/start"), None)
    assert fake.calls[0][2].rstrip().endswith("\u2800") or "\u2800" in fake.calls[0][2]


# -- Bale ----------------------------------------------------------------------------------------------------------------------
class FakeBale:
    def __init__(self):
        self.requests, self.next = [], 500

    def handler(self, request: httpx.Request):
        method = request.url.path.rsplit("/", 1)[-1]
        ctype = request.headers.get("content-type", "")
        body = json.loads(request.content) if "json" in ctype else {"_multipart": True}
        self.requests.append((method, body))
        if method == "sendMessage":
            self.next += 1
            return httpx.Response(200, json={"ok": True, "result": {"message_id": self.next}})
        if method == "editMessageText" and body.get("message_id") == 999:
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "message to edit not found"})
        return httpx.Response(200, json={"ok": True, "result": True})


def bale(db):
    eng = Engine(db)
    fake = FakeBale()
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return eng, BaleAdapter(eng, "tok", api="https://bale.test", client=client), fake


def bale_msg(text, mid=1, uid=77):
    return {"update_id": 1, "message": {"message_id": mid, "chat": {"id": uid, "type": "private"},
                                        "from": {"id": uid, "first_name": "Sara"}, "text": text}}


async def test_bale_start_sends_markdown_with_inline_keyboard(db):
    eng, a, fake = bale(db)
    await a._handle_update(bale_msg("/start"))
    method, body = fake.requests[0]
    assert method == "sendMessage" and body["chat_id"] == "77"
    assert "*Welcome to Didbaan*" in body["text"].replace("\\", "") or "Welcome to Didbaan" in body["text"]
    assert body["reply_markup"]["inline_keyboard"][0][0] == {"text": "Just me", "callback_data": "onb:kind:personal"}
    assert eng.acc.find_identity("bale", "77")["name"] == "Sara"


async def test_bale_callback_edits_and_answers(db):
    eng, a, fake = bale(db)
    await a._handle_update(bale_msg("/start"))
    cb = {"update_id": 2, "callback_query": {"id": "c1", "from": {"id": 77, "first_name": "Sara"}, "data": "onb:kind:personal",
                                             "message": {"message_id": 501, "chat": {"id": 77, "type": "private"}, "text": "x"}}}
    await a._handle_update(cb)
    import asyncio
    await asyncio.sleep(0.05)
    methods = [m for m, _ in fake.requests]
    assert "editMessageText" in methods and "answerCallbackQuery" in methods
    edit = next(b for m, b in fake.requests if m == "editMessageText")
    assert edit["message_id"] == 501


async def test_bale_edit_of_a_deleted_message_sends_a_new_one(db):
    eng, a, fake = bale(db)
    await a._handle_update(bale_msg("/start"))
    ident = eng.acc.find_identity("bale", "77")
    eng.acc.set_identity_meta(ident["id"], panel=999)
    await a._handle_update(bale_msg("/cancel", mid=2))
    assert [m for m, _ in fake.requests].count("sendMessage") >= 2


async def test_bale_budget_works_end_to_end(db):
    eng, a, fake = bale(db)
    await a._handle_update(bale_msg("/start"))
    for data in ("onb:kind:personal", "onb:name", "onb:cur:Toman"):
        ident = eng.acc.find_identity("bale", "77")
        await a._handle_update({"update_id": 3, "callback_query": {"id": "c", "from": {"id": 77, "first_name": "Sara"},
                                "data": data, "message": {"message_id": ident["meta"]["panel"], "chat": {"id": 77, "type": "private"}, "text": "x"}}})
    ws = eng.acc.current(eng.acc.find_identity("bale", "77")["user_id"])
    assert ws["name"] == "My budget"


async def test_bale_ignores_groups_and_non_text(db):
    eng, a, fake = bale(db)
    assert a._incoming({"update_id": 1, "message": {"message_id": 1, "chat": {"id": 1, "type": "group"}, "text": "x"}}) is None
    assert a._incoming({"update_id": 1, "message": {"message_id": 1, "chat": {"id": 1, "type": "private"}, "from": {"id": 1}}}) is None


@pytest.mark.parametrize("raw,expected", [("/start@Bot ABCD-EFGH", ("start", ["ABCD-EFGH"]))])
def test_bale_command_parsing(db, raw, expected):
    eng, a, fake = bale(db)
    inc = a._incoming(bale_msg(raw))
    assert (inc.command, inc.args) == expected
