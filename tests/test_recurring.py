"""Recurring entries: the store rules, the form, and the scheduler that posts or asks."""
import threading

import pytest
from chat import make, start_budget, texts

from didbaan import config
from didbaan.engine.jobs import Scheduler
from didbaan.store import StoreError, WorkspaceStore
from didbaan.util import fmt, occurrence, set_timezone, today_j


def uid(eng, c):
    return eng.acc.find_identity("telegram", c.user)["user_id"]


def store_of(eng, c):
    return WorkspaceStore(eng.db, eng.acc.current(uid(eng, c))["id"])


@pytest.fixture
def ws(acc):
    set_timezone("Asia/Tehran")
    u, _ = acc.sign_up("telegram", 1, 1, "Ada")
    w = acc.create_workspace(u["id"], "Home")
    return WorkspaceStore(acc.db, w["id"]), u["id"], acc


# -- the store ---------------------------------------------------------------------------------------------------------------
def test_add_and_list(ws):
    st, uid_, _ = ws
    r = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "Rent", 12_000_000, 5, "ask", by=uid_)
    assert st.recurring() == [{"row": r["row"], "type": "Expense", "cat": "Housing", "sub": "Rent / Mortgage",
                               "desc": "Rent", "amount": 12_000_000.0, "day": 5, "mode": "ask", "active": True,
                               "last": "", "by": uid_}]


@pytest.mark.parametrize("kw", [dict(ttype="Debt"), dict(day=0), dict(day=32), dict(amount=0), dict(amount="x"),
                                dict(mode="maybe"), dict(sub="Nope")])
def test_bad_recurring_is_refused(ws, kw):
    st, _, _ = ws
    args = dict(ttype="Expense", cat="Housing", sub="Rent / Mortgage", desc="", amount=1, day=5, mode="ask")
    args.update(kw)
    with pytest.raises(StoreError):
        st.add_recurring(**args)


def test_limit(ws, monkeypatch):
    from didbaan import store
    monkeypatch.setattr(store, "MAX_RECURRING", 2)
    st, _, _ = ws
    for _ in range(2):
        st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 5, "ask")
    with pytest.raises(StoreError, match="can hold"):
        st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 5, "ask")


def test_a_day_that_already_passed_starts_next_month(ws):
    st, _, _ = ws
    import jdatetime
    t = jdatetime.date(1405, 9, 23)
    st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 5, "ask", today=t)          # day 5 is behind us
    st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 25, "ask", today=t)         # day 25 is still ahead
    past, ahead = st.recurring()
    assert past["last"] == "1405-09" and ahead["last"] == ""
    assert st.due_recurring(t) == []
    assert [r["day"] for r in st.due_recurring(jdatetime.date(1405, 9, 25))] == [25]
    assert [r["day"] for r in st.due_recurring(jdatetime.date(1405, 10, 5))] == [5]          # earlier months are never replayed


def test_due_follows_the_day_and_clamps_short_months(ws):
    import jdatetime
    st, _, _ = ws
    st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 31, "ask")
    assert st.due_recurring(jdatetime.date(1405, 11, 29)) == []           # Bahman has 30 days: due on the 30th
    assert len(st.due_recurring(jdatetime.date(1405, 11, 30))) == 1
    st2_day = occurrence(1405, 12, 31)                                    # Esfand 1405 has 29 days
    assert st2_day.day == 29 and len(st.due_recurring(jdatetime.date(1405, 12, 29))) == 1


def test_paused_ones_are_never_due(ws):
    import jdatetime
    st, _, _ = ws
    r = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 5, "ask")
    st.update_recurring(r["row"], active=False)
    assert st.due_recurring(jdatetime.date(1405, 9, 20)) == []
    st.update_recurring(r["row"], active=True)
    assert len(st.due_recurring(jdatetime.date(1405, 9, 20))) == 1


def test_settle_posts_once_with_the_right_date_sign_and_type(ws):
    st, uid_, _ = ws
    r = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "Rent", 100, 5, "auto", by=uid_)
    out = st.settle_recurring(r["row"], "1405-09", True, None, True)
    assert out["date"] == "1405-09-05" and out["amount"] == -100.0
    assert st.settle_recurring(r["row"], "1405-09", True) is None            # the same month never twice
    tx = st.tx_rows()
    assert [(t["date"], t["amount"], t["type"], t["desc"]) for t in tx] == [("1405-09-05", -100.0, "Expense", "Rent")]
    assert st.last_undoable(uid_) is None                                     # not an "undo last" entry
    out2 = st.settle_recurring(r["row"], "1405-10", True)
    assert out2["date"] == "1405-10-05"
    inc = st.add_recurring("Income", "Income", "Salary", "Pay", 500, 1, "auto")
    assert st.settle_recurring(inc["row"], "1405-09", True)["amount"] == 500.0


def test_skip_marks_the_month_without_an_entry(ws):
    st, _, _ = ws
    r = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 5, "ask")
    assert st.settle_recurring(r["row"], "1405-09", False)["skipped"]
    assert st.tx_rows() == [] and st.settle_recurring(r["row"], "1405-09", True) is None


def test_two_people_answering_at_once_post_exactly_one_entry(ws):
    st, uid_, _ = ws
    r = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 7, 5, "ask")
    results = []
    ts = [threading.Thread(target=lambda: results.append(st.settle_recurring(r["row"], "1405-09", True, uid_)))
          for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len([x for x in results if x]) == 1 and len(st.tx_rows()) == 1


def test_other_budgets_recurring_entries_are_out_of_reach(acc):
    a, _ = acc.sign_up("telegram", 1, 1, "A")
    b, _ = acc.sign_up("telegram", 2, 2, "B")
    sa = WorkspaceStore(acc.db, acc.create_workspace(a["id"], "A")["id"])
    sb = WorkspaceStore(acc.db, acc.create_workspace(b["id"], "B")["id"])
    r = sa.add_recurring("Expense", "Housing", "Rent / Mortgage", "", 1, 5, "ask")
    for fn in (lambda: sb.update_recurring(r["row"], active=False), lambda: sb.delete_recurring(r["row"])):
        with pytest.raises(StoreError):
            fn()
    assert sb.settle_recurring(r["row"], "1405-09", True) is None and sa.tx_rows() == [] and sb.tx_rows() == []


# -- through the chat -----------------------------------------------------------------------------------------------------------
async def add_rent(c, mode="Ask me to confirm", day="5", amount="12m"):
    await c.say("/recurring")
    await c.tap("Add a recurring entry")
    await c.tap("Expense")
    await c.tap("Housing")
    await c.tap("Rent / Mortgage")
    await c.say("Rent")
    await c.say(amount)
    await c.say(day)
    await c.tap(mode)
    await c.tap("Save")


async def test_the_form_creates_a_recurring_entry(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await add_rent(c)
    assert "Recurring entry saved" in texts(c) and "day 5" in texts(c)
    [r] = store_of(eng, c).recurring()
    assert (r["sub"], r["amount"], r["day"], r["mode"], r["type"]) == ("Rent / Mortgage", 12_000_000.0, 5, "ask", "Expense")
    await c.say("/recurring")
    assert "Rent" in c.screen and "day 5" in c.screen


async def test_item_screen_pause_mode_and_delete(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await add_rent(c)
    await c.say("/recurring")
    await c.tap("Rent")
    await c.tap("Pause")
    assert store_of(eng, c).recurring()[0]["active"] is False and "Paused" in c.screen
    await c.tap("Resume")
    await c.tap("Post by itself")
    assert store_of(eng, c).recurring()[0]["mode"] == "auto"
    await c.tap("Delete")
    await c.tap("Delete")
    assert store_of(eng, c).recurring() == [] and "None yet" in c.screen


async def test_post_now_from_the_item_screen(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await add_rent(c, day=str(today_j().day))
    await c.say("/recurring")
    await c.tap("Rent")
    await c.tap("Post this month's now")
    assert "Posted" in texts(c)
    assert [t["amount"] for t in store_of(eng, c).tx_rows()] == [-12_000_000.0]
    await c.say("/recurring")
    await c.tap("Rent")
    assert "Post this month's now" not in [t for t, _ in c.buttons()]


async def test_viewer_may_look_but_not_touch(db):
    from didbaan.engine.types import Incoming
    eng, chat = make(db)
    ada, vic = chat.client(1, "Ada"), chat.client(2, "Vic")
    await start_budget(ada, "Family")
    await add_rent(ada)
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    await ada.tap("Viewer")
    await vic.say("/join " + ada.screen.split("Code: ")[1].split()[0])
    await vic.say("/recurring")
    assert "Rent" in vic.screen and "Add a recurring entry" not in [t for t, _ in vic.buttons()]
    before = store_of(eng, ada).recurring()[0]
    rid = before["row"]
    for data in (f"rc:pa:{rid}", f"rc:mo:{rid}", f"rc:dely:{rid}", f"rc:post:{rid}", f"rc:skip:{rid}", "act:add_recurring"):
        await chat.dispatch(Incoming(platform="telegram", user="2", chat="2", name="Vic", kind="callback", data=data,
                                     ref=vic.last.id, caps=chat.caps))
    r = store_of(eng, ada).recurring()[0]
    assert r == before and store_of(eng, ada).tx_rows() == []


# -- the scheduler -----------------------------------------------------------------------------------------------------------------
async def shared_pair(db, mode):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    await ada.tap("Editor")
    await bob.say("/join " + ada.screen.split("Code: ")[1].split()[0])
    st = store_of(eng, ada)
    st.add_recurring("Expense", "Housing", "Rent / Mortgage", "Rent", 100, today_j().day, mode, by=uid(eng, ada))
    return eng, chat, ada, bob, st


async def test_auto_entries_are_posted_and_everyone_is_told_once(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 0)
    eng, chat, ada, bob, st = await shared_pair(db, "auto")
    sched = Scheduler(eng, chat.deliver)
    await sched.tick()
    await sched.tick()
    assert [t["desc"] for t in st.tx_rows()] == ["Rent"]
    for c in (ada, bob):
        assert sum("Posted automatically" in m.text for m in c.bot_msgs) == 1


async def test_ask_mode_asks_the_editors_and_the_first_answer_wins(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 0)
    eng, chat, ada, bob, st = await shared_pair(db, "ask")
    await Scheduler(eng, chat.deliver).tick()
    for c in (ada, bob):
        assert "Recurring entry due" in c.last.text and ("Post it", f"rc:post:{st.recurring()[0]['row']}") in c.buttons()
    assert st.tx_rows() == []
    await bob.tap("Post it")
    assert "Posted" in bob.screen and len(st.tx_rows()) == 1
    await ada.tap("Post it")                                   # Ada's question is stale now
    assert "already handled" in ada.screen and len(st.tx_rows()) == 1


async def test_skip_from_the_question(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 0)
    eng, chat, ada, bob, st = await shared_pair(db, "ask")
    await Scheduler(eng, chat.deliver).tick()
    await ada.tap("Skip this month")
    assert st.tx_rows() == [] and st.recurring()[0]["last"] == fmt(today_j())[:7]


async def test_viewers_are_not_asked_but_are_told_about_automatic_ones(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 0)
    eng, chat = make(db)
    ada, vic = chat.client(1, "Ada"), chat.client(2, "Vic")
    await start_budget(ada, "Family")
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    await ada.tap("Viewer")
    await vic.say("/join " + ada.screen.split("Code: ")[1].split()[0])
    st = store_of(eng, ada)
    st.add_recurring("Expense", "Housing", "Rent / Mortgage", "Rent", 100, today_j().day, "ask")
    st.add_recurring("Expense", "Housing", "Rent / Mortgage", "Auto", 5, today_j().day, "auto")
    await Scheduler(eng, chat.deliver).tick()
    assert "Recurring entry due" in texts(ada) and "Recurring entry due" not in texts(vic)
    assert "Posted automatically" in texts(vic)


async def test_a_missed_day_is_caught_up_and_a_paused_one_is_left_alone(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 0)
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    st = store_of(eng, c)
    a = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "caught up", 5, 1, "auto")      # day 1 has long passed
    b = st.add_recurring("Expense", "Housing", "Rent / Mortgage", "paused", 5, 1, "auto")
    st.update_recurring(b["row"], active=False)
    await Scheduler(eng, chat.deliver).tick()
    assert [t["desc"] for t in st.tx_rows()] == ["caught up"] and a["row"]


async def test_nothing_happens_before_the_reminder_hour(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 23)
    from datetime import datetime
    eng, chat, ada, bob, st = await shared_pair(db, "auto")
    early = datetime.now(config.TZ).replace(hour=3, minute=0)
    await Scheduler(eng, chat.deliver).tick(now=early)
    assert st.tx_rows() == []


async def test_ask_is_repeated_after_two_days_not_every_day(db, monkeypatch):
    monkeypatch.setattr(config, "REMINDER_HOUR", 0)
    eng, chat, ada, bob, st = await shared_pair(db, "ask")
    sched = Scheduler(eng, chat.deliver)
    await sched.tick()
    await sched.tick()
    assert sum("Recurring entry due" in m.text for m in ada.bot_msgs) == 1
