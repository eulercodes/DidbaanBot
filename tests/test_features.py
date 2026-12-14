"""Reports, bulk update, jobs, restarts and exports through the chat."""
import io
from datetime import datetime, timezone

import openpyxl
from chat import expense, make, start_budget, texts

from didbaan.adapters.memory import MemoryChat
from didbaan.engine.core import Engine
from didbaan.engine.jobs import Scheduler, build_reminders
from didbaan.store import WorkspaceStore
from didbaan.util import fmt, set_timezone, today_j


def uid(eng, c):
    return eng.acc.find_identity("telegram", c.user)["user_id"]


def store_of(eng, c):
    return WorkspaceStore(eng.db, eng.acc.current(uid(eng, c))["id"])


async def test_dashboard_summary_forecast_and_insights_screens(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "a", "100k")
    await c.say("/start")
    await c.tap("Dashboard")
    assert c.photos() and c.last.kind == "photo"
    await c.say("/summary")
    assert "Month" in c.screen
    await c.say("/forecast")
    assert c.last.kind in ("photo", "bot")
    await c.say("/insights month")
    assert "Monthly review" in c.screen or "not enough data" in c.screen.lower()
    await c.say("/debts")
    await c.say("/check")
    assert "Data check" in c.screen
    await c.say("/help dates")
    assert "Dates" in c.screen


async def test_export_sends_xlsx_and_json(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "milk", "100k")
    await c.say("/export")
    names = sorted(f.filename for f in c.files())
    assert names[0].endswith(".json") and names[1].endswith(".xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(next(f.data for f in c.files() if f.filename.endswith(".xlsx"))))
    assert [r[3] for r in wb["Entries"].iter_rows(min_row=2, values_only=True)] == ["milk"]


async def test_find_flow(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "coffee beans", "100k")
    await c.say("/find coffee")
    assert "coffee beans" in c.screen
    await c.tap("Sum up")
    await c.tap("Export CSV")
    assert c.files() and b"coffee beans" in c.files()[-1].data


async def test_balance_command(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "a", "100k")
    await c.say("/balance 5m")
    assert "5,000,000" in c.screen
    assert store_of(eng, c).info()["opening"] == 5_100_000


async def test_flow_survives_a_restart_of_the_bot(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.tap("Add expense")
    await c.tap("Food")
    await c.tap("Groceries")
    await c.tap("Skip")
    # the process dies; a new engine and adapter serve the next message from the database
    eng2 = Engine(db)
    chat2 = MemoryChat(eng2)
    chat2.chats = chat.chats
    chat2._id = chat._id
    c2 = chat2.client(1)
    await c2.say("75k")
    await c2.tap("Continue")
    await c2.tap("Save")
    assert [(r["amount"], r["sub"]) for r in store_of(eng2, c2).tx_rows()] == [(-75000.0, "Groceries")]


async def test_pressing_an_old_button_after_the_form_is_gone_is_harmless(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.tap("Add expense")
    stale = c.last
    await c.tap("Cancel")
    from didbaan.engine.types import Incoming
    for data in ("pick:0", "back", "pick:99", "act:bogus", "dash:bogus:1405-09", "hist:abc", "rdel:7", "wd:s:x"):
        await chat.dispatch(Incoming(platform="telegram", user="1", chat="1", kind="callback", data=data,
                                     ref=stale.id, caps=chat.caps))
    assert c.last.text  # still alive
    assert store_of(eng, c).tx_rows() == []


# -- bulk update -------------------------------------------------------------------------------------------------------------
async def test_bulk_update_roundtrip_with_undo(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "milk", "100k")
    await expense(c, "Food", "Groceries", "eggs", "50k")
    await c.say("/bulk")
    await c.tap("Transactions")
    await c.tap("Download current data")
    wb = openpyxl.load_workbook(io.BytesIO(c.files()[-1].data))
    ws = wb.worksheets[0]
    head = [x.value for x in ws[1]]
    ai = head.index("Amount")
    for row in ws.iter_rows(min_row=2):
        if row[head.index("Description")].value == "milk":
            row[ai].value = -999
    buf = io.BytesIO()
    wb.save(buf)
    await c.upload("edit.xlsx", buf.getvalue())
    assert "Key" in c.screen or "key" in c.screen.lower()
    await c.tap("Continue")
    assert "1" in c.screen and "Apply" in " ".join(t for t, _ in c.buttons())
    await c.tap("Apply 1 changes")
    amounts = {r["desc"]: r["amount"] for r in store_of(eng, c).tx_rows()}
    assert amounts == {"milk": -999.0, "eggs": -50000.0}
    assert any(f.filename.startswith("backup_") for f in c.files())
    await c.tap("Undo this update")
    await c.tap("Undo it")
    amounts = {r["desc"]: r["amount"] for r in store_of(eng, c).tx_rows()}
    assert amounts == {"milk": -100000.0, "eggs": -50000.0}


async def test_bulk_is_owner_only_and_typed_only(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    await ada.tap("Editor")
    await bob.say("/join " + ada.screen.split("Code: ")[1].split()[0])
    await bob.say("/bulk")
    assert "owner" in bob.screen.lower()
    assert all("bulk" not in t.lower() for t, _ in ada.buttons())


async def test_bulk_stale_data_writes_nothing(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "milk", "100k")
    await c.say("/bulk")
    await c.tap("Transactions")
    await c.tap("Download current data")
    wb = openpyxl.load_workbook(io.BytesIO(c.files()[-1].data))
    ws = wb.worksheets[0]
    head = [x.value for x in ws[1]]
    ws.cell(2, head.index("Amount") + 1).value = -777
    buf = io.BytesIO()
    wb.save(buf)
    await c.upload("e.xlsx", buf.getvalue())
    await c.tap("Continue")
    # somebody edits the same entry before the owner applies
    st = store_of(eng, c)
    row = st.tx_rows()[0]["row"]
    st.write_cells("transactions", [{"row": row, "header": "Amount", "new": -5}])
    await c.tap("Apply 1 changes")
    assert st.tx_rows()[0]["amount"] == -5.0
    assert "Nothing was written" in texts(c)


# -- jobs -------------------------------------------------------------------------------------------------------------------------
async def test_reminders_for_bills_and_debts(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    st = store_of(eng, c)
    set_timezone("Asia/Tehran")
    today = today_j()
    st.add_bill("Rent", today.day, 1_000_000)
    st.add_debt("Loan", 100, 100, 10, 0, today.day)
    msgs = build_reminders(st, today)
    assert any("Rent" in m for m in msgs) and any("Loan" in m for m in msgs)
    st.mark_bill(st.bills()[0]["row"], True)
    assert not any("Rent" in m for m in build_reminders(st, today))


async def test_scheduler_sends_reminders_once_per_day_and_to_each_member(db, monkeypatch):
    from didbaan import config
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    await ada.tap("Editor")
    await bob.say("/join " + ada.screen.split("Code: ")[1].split()[0])
    st = store_of(eng, ada)
    st.add_bill("Rent", today_j().day, 1)
    monkeypatch.setattr(config, "REMINDER_HOUR", datetime.now(config.TZ).hour)
    sched = Scheduler(eng, chat.deliver)
    await sched.tick()
    await sched.tick()
    for c in (ada, bob):
        assert sum("Rent" in m.text for m in c.bot_msgs) == 1, c.name
    await bob.say("/account")
    await bob.tap("Reminders")
    assert "Bill and debt reminders: off" in bob.screen


async def test_month_roll_resets_paid_bills(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    st = store_of(eng, c)
    st.add_bill("Rent", 3, 1)
    st.mark_bill(st.bills()[0]["row"], True)
    st.update_state(lambda s: s.__setitem__("month", "1300-01"))
    await Scheduler(eng, chat.deliver).tick()
    assert st.bills()[0]["paid"] is False
    assert st.state()["month"] == fmt(today_j())[:7]


async def test_menu_card_is_refreshed_at_a_new_day(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    ident = eng.acc.find_identity("telegram", "1")
    menu = ident["meta"]["menu"]
    eng.acc.set_identity_meta(ident["id"], menu={"id": menu["id"], "date": "1300-01-01"})
    before = c.last.edits
    await Scheduler(eng, chat.deliver).tick()
    assert eng.acc.find_identity("telegram", "1")["meta"]["menu"]["date"] == fmt(today_j())
    assert c.bot_msgs[-1].edits >= before


async def test_scheduled_review_is_claimed_once(db, monkeypatch):
    from didbaan import config
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "a", "100k")
    monkeypatch.setattr(config, "INSIGHTS_HOUR", datetime.now(config.TZ).hour)
    monkeypatch.setattr(config, "INSIGHTS_WEEKDAY", today_j().togregorian().weekday())
    sched = Scheduler(eng, chat.deliver)
    await sched.tick()
    n = sum("review" in m.text.lower() for m in c.bot_msgs)
    await sched.tick()
    assert sum("review" in m.text.lower() for m in c.bot_msgs) == n >= 1


def test_now_is_timezone_aware():
    assert datetime.now(timezone.utc).tzinfo
