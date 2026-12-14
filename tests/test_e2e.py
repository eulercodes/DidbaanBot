"""The whole bot, end to end, through the in-memory chat app: sign-up, budgets, sharing, roles, privacy."""
from chat import drive, expense, make, start_budget, texts

from didbaan.store import WorkspaceStore


async def entries(eng, c):
    ws = eng.acc.current(eng.acc.find_identity("telegram", c.user)["user_id"])
    return WorkspaceStore(eng.db, ws["id"]).tx_rows()


# -- sign-up and the first budget ----------------------------------------------------------------------------------------------
async def test_new_person_is_offered_the_four_kinds(db):
    eng, chat = make(db)
    ada = chat.client(1, "Ada")
    await ada.say("/start")
    labels = [t for t, _ in ada.buttons()]
    assert labels[:4] == ["Just me", "Couple", "Family", "Business"] and "I have an invite code" in labels


async def test_personal_budget_gets_menu_and_categories(db):
    eng, chat = make(db)
    ada = chat.client(1, "Ada")
    await start_budget(ada)
    assert "My budget is ready" in texts(ada)
    assert ("Add expense", "act:expense") in ada.buttons()
    ws = eng.acc.current(eng.acc.find_identity("telegram", "1")["user_id"])
    assert ws["kind"] == "personal" and ws["role"] == "owner"
    assert any(c["cat"] == "Food" for c in WorkspaceStore(db, ws["id"]).categories())


async def test_business_budget_has_its_own_categories(db):
    eng, chat = make(db)
    b = chat.client(2, "Bo")
    await start_budget(b, "Business", "Acme Ltd", "USD")
    ws = eng.acc.current(eng.acc.find_identity("telegram", "2")["user_id"])
    cats = {c["cat"] for c in WorkspaceStore(db, ws["id"]).categories()}
    assert ws["name"] == "Acme Ltd" and ws["currency"] == "USD" and {"Payroll", "Cost of Goods"} <= cats
    assert "Housing" not in cats


async def test_typed_currency_and_typed_name(db):
    eng, chat = make(db)
    c = chat.client(1)
    await c.say("/start")
    await c.tap("Family")
    await c.say("The  Smiths")
    await c.tap("Other")
    await c.say("GBP")
    ws = eng.acc.current(eng.acc.find_identity("telegram", "1")["user_id"])
    assert ws["currency"] == "GBP" and ws["kind"] == "family"


async def test_start_again_does_not_create_a_second_budget(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.say("/start")
    await c.say("/start")
    assert len(eng.acc.memberships(eng.acc.find_identity("telegram", "1")["user_id"])) == 1


# -- entries ---------------------------------------------------------------------------------------------------------------------
async def test_add_expense_and_income_flow(db):
    eng, chat = make(db)
    c = chat.client(1, "Ada")
    await start_budget(c)
    await expense(c, "Food", "Groceries", "bread", "120k")
    await c.say("/start")
    await c.tap("Add income")
    await drive(c, "50m")
    rows = await entries(eng, c)
    assert [(r["cat"], r["sub"], r["desc"], r["amount"], r["type"]) for r in rows][0] == (
        "Food", "Groceries", "bread", -120000.0, "Expense")
    assert [(r["cat"], r["amount"], r["type"]) for r in rows][1] == ("Income", 50_000_000.0, "Income")
    assert "Saved" in texts(c)


async def test_wrong_amount_is_refused_and_asked_again(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.tap("Add expense")
    await c.tap("Food")
    await c.tap("Groceries")
    await c.tap("Skip")
    await c.say("lots")
    assert "amount" in c.screen.lower() and await entries(eng, c) == []
    await c.say("0")
    assert await entries(eng, c) == []
    await c.say("-5")
    await c.say("5k")
    assert c.screen.startswith("Add expense")


async def test_cancel_and_back_keep_the_budget_clean(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.tap("Add expense")
    await c.tap("Food")
    await c.tap("Back")
    assert "category" in c.screen.lower()
    await c.tap("Cancel")
    assert "Cancelled" in c.screen
    assert await entries(eng, c) == []


async def test_typed_command_cancels_the_open_form_and_answers_in_a_new_message(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.tap("Add expense")
    n = len(c.bot_msgs)
    await c.say("/summary")
    assert len(c.bot_msgs) > n
    await c.say("hello")                  # no open form any more: it is just the menu
    assert "Use the menu" in texts(c)


async def test_undo_removes_my_last_entry(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "a", "10k")
    await expense(c, "Food", "Groceries", "b", "20k")
    await c.tap("More")
    await c.tap("Undo last entry")
    assert "b" in c.screen
    await c.tap("Undo it")
    rows = await entries(eng, c)
    assert [r["desc"] for r in rows] == ["a"]


async def test_history_delete_flow(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await expense(c, "Food", "Groceries", "a", "10k")
    await c.tap("History")
    await c.tap("Del 1")
    await c.tap("Delete")
    assert await entries(eng, c) == []
    assert "History" in c.screen


async def test_debt_payment_updates_balance(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    ws = eng.acc.current(eng.acc.find_identity("telegram", "1")["user_id"])
    WorkspaceStore(db, ws["id"]).add_debt("Car loan", 1000000, 800000, 100000, 0.0, 5)
    await c.tap("Pay a debt")
    await drive(c, "300k")
    assert WorkspaceStore(db, ws["id"]).debts()[0]["current"] == 500000


async def test_bank_sms_is_read_and_saved(db):
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.say("Withdrawal 250,000 Rial from account 1234 at 12:05. Balance 9,000,000")
    assert "250,000" in c.screen                    # the amount was read from the message
    await drive(c, "250000")
    rows = await entries(eng, c)
    assert [(r["amount"], r["type"]) for r in rows] == [(-250000.0, "Expense")]
    assert not [m for m in c.chat.msgs if m.kind == "user" and not m.deleted and "Withdrawal" in m.html]   # message was removed

async def test_viewer_sees_no_add_buttons_and_cannot_force_them(db):
    eng, chat = make(db)
    owner, viewer = chat.client(1, "Owner"), chat.client(2, "Vera")
    await start_budget(owner, "Couple")
    await owner.tap("More")
    await owner.tap("Budgets and sharing")
    await owner.tap("Invite someone")
    await owner.tap("Viewer")
    code = owner.screen.split("Code: ")[1].split()[0]
    await viewer.say(f"/join {code}")
    labels = [t for t, _ in viewer.buttons()]
    assert "Add expense" not in labels and "Dashboard" in labels
    # a hand-made callback (the button is not on screen) is refused as well
    from didbaan.engine.types import Incoming
    inc = Incoming(platform="telegram", user="2", chat="2", name="Vera", kind="callback", data="act:expense",
                   ref=viewer.last.id, caps=chat.caps)
    await chat.dispatch(inc)
    assert "view-only" in viewer.screen or "can only" in viewer.screen
    assert await entries(eng, owner) == []
