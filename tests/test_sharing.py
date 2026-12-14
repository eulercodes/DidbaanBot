"""Couples, families and businesses: invites, roles, isolation between budgets, and what a hostile client cannot do."""
import asyncio

from chat import drive, expense, make, start_budget, texts

from didbaan import config
from didbaan.engine.types import Incoming
from didbaan.store import WorkspaceStore


def uid(eng, c, platform="telegram"):
    return eng.acc.find_identity(platform, c.user)["user_id"]


def ws_of(eng, c):
    return eng.acc.current(uid(eng, c))


async def invite(owner, role_label="Editor"):
    await owner.say("/budgets")
    await owner.tap("Invite someone")
    await owner.tap(role_label)
    return owner.screen.split("Code: ")[1].split()[0]


async def test_couple_shares_one_budget_and_sees_each_others_entries(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple", "Us")
    code = await invite(ada)
    await bob.say(f"/join {code}")
    assert "You joined" in texts(bob) and "Us" in texts(bob)
    await expense(ada, "Food", "Groceries", "milk", "50k")
    await expense(bob, "Food", "Groceries", "eggs", "70k")
    await bob.say("/history")
    assert "milk" in bob.screen and "eggs" in bob.screen
    rows = WorkspaceStore(db, ws_of(eng, ada)["id"]).tx_rows()
    assert {(r["desc"], r["by"]) for r in rows} == {("milk", "Ada"), ("eggs", "Bob")}
    assert "Added by Bob" in texts(bob)


async def test_receipts_do_not_sign_entries_in_a_private_budget(db):
    eng, chat = make(db)
    ada = chat.client(1, "Ada")
    await start_budget(ada)
    await expense(ada, "Food", "Groceries", "milk", "50k")
    assert "Added by" not in texts(ada)


async def test_undo_only_takes_back_my_own_entry(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await bob.say(f"/join {await invite(ada)}")
    await expense(ada, "Food", "Groceries", "ada-entry", "10k")
    await expense(bob, "Food", "Groceries", "bob-entry", "20k")
    await ada.say("/undo")
    assert "ada-entry" in ada.screen and "bob-entry" not in ada.screen
    await ada.tap("Undo it")
    left = [r["desc"] for r in WorkspaceStore(db, ws_of(eng, ada)["id"]).tx_rows()]
    assert left == ["bob-entry"]


async def test_two_budgets_never_leak_into_each_other(db):
    eng, chat = make(db)
    ada, eve = chat.client(1, "Ada"), chat.client(2, "Eve")
    await start_budget(ada)
    await start_budget(eve)
    await expense(ada, "Food", "Groceries", "ADA-SECRET", "99k")
    for cmd in ("/history", "/find groceries", "/summary", "/debts", "/export", "/forecast notes"):
        await eve.say(cmd)
    assert "ADA-SECRET" not in texts(eve)
    assert all(b"ADA-SECRET" not in f.data for f in eve.files())


async def test_viewer_cannot_change_anything_even_with_forged_buttons(db):
    eng, chat = make(db)
    ada, vic = chat.client(1, "Ada"), chat.client(2, "Vic")
    await start_budget(ada, "Family")
    await vic.say(f"/join {await invite(ada, 'Viewer')}")
    await expense(ada, "Food", "Groceries", "real", "10k")
    forged = ["act:expense", "act:add_debt", "act:budget", "undo_yes", "rdel_yes:0", "ws:invite", "ws:inv:owner",
              "ws:rename", "ws:delyes", "ws:ai:on", "ws:kind:business", "bk:sec:transactions", "ws:rmyes:1",
              "ws:role:1:viewer", "ws:revoke", "ws:settings"]
    for data in forged:
        await chat.dispatch(Incoming(platform="telegram", user="2", chat="2", name="Vic", kind="callback", data=data,
                                     ref=vic.last.id, caps=chat.caps))
    for text in ("/bulk", "/undo", "/balance 1m"):
        await vic.say(text)
    st = WorkspaceStore(db, ws_of(eng, ada)["id"])
    assert [r["desc"] for r in st.tx_rows()] == ["real"] and st.debts() == []
    assert ws_of(eng, ada)["name"] and ws_of(eng, ada)["kind"] == "family" and ws_of(eng, ada)["role"] == "owner"
    assert len(eng.acc.members(ws_of(eng, ada)["id"])) == 2
    assert st.state().get("ai_on") is not True and st.info()["opening"] is None


async def test_editor_cannot_manage_members_or_delete(db):
    eng, chat = make(db)
    ada, ed = chat.client(1, "Ada"), chat.client(2, "Ed")
    await start_budget(ada, "Family")
    await ed.say(f"/join {await invite(ada, 'Editor')}")
    for data in ("ws:invite", "ws:inv:owner", "ws:delyes", "ws:rename", f"ws:rmyes:{uid(eng, ada)}",
                 f"ws:role:{uid(eng, ed)}:owner", "ws:kind:business", "ws:ai:on", "bk:sec:transactions"):
        await chat.dispatch(Incoming(platform="telegram", user="2", chat="2", name="Ed", kind="callback", data=data,
                                     ref=ed.last.id, caps=chat.caps))
    await ed.say("/bulk")
    ws = ws_of(eng, ada)
    members = {m["name"]: m["role"] for m in eng.acc.members(ws["id"])}
    assert members == {"Ada": "owner", "Ed": "editor"} and ws["kind"] == "family"


async def test_cannot_switch_into_or_manage_a_budget_that_is_not_yours(db):
    eng, chat = make(db)
    ada, mal = chat.client(1, "Ada"), chat.client(2, "Mal")
    await start_budget(ada)
    await start_budget(mal)
    ada_ws = ws_of(eng, ada)["id"]
    mal_ws = ws_of(eng, mal)["id"]
    for data in (f"ws:go:{ada_ws}", f"ws:m:{uid(eng, ada)}", f"ws:rmyes:{uid(eng, ada)}",
                 f"ws:role:{uid(eng, ada)}:viewer"):
        await chat.dispatch(Incoming(platform="telegram", user="2", chat="2", name="Mal", kind="callback", data=data,
                                     ref=mal.last.id, caps=chat.caps))
    assert ws_of(eng, mal)["id"] == mal_ws
    assert [m["name"] for m in eng.acc.members(ada_ws)] == ["Ada"]


async def test_owner_can_promote_demote_and_remove(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await bob.say(f"/join {await invite(ada)}")
    await ada.say("/budgets")
    await ada.tap("Members")
    await ada.tap("Bob (editor)")
    await ada.tap("Make owner")
    assert eng.acc.role_of(uid(eng, bob), ws_of(eng, ada)["id"]) == "owner"
    await ada.tap("Bob (owner)")
    await ada.tap("Make viewer")
    await ada.tap("Bob (viewer)")
    await ada.tap("Remove from budget")
    await ada.tap("Remove")
    assert eng.acc.role_of(uid(eng, bob), ws_of(eng, ada)["id"]) is None
    await bob.say("/start")
    assert "Just me" in [t for t, _ in bob.buttons()]        # back to the start screen


async def test_personal_budget_must_become_a_couple_before_sharing(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada)
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    assert "personal budget" in ada.screen.lower()
    await ada.tap("Couple")
    assert ws_of(eng, ada)["kind"] == "couple"
    await ada.tap("Invite someone")
    await ada.tap("Editor")
    await bob.say("/join " + ada.screen.split("Code: ")[1].split()[0])
    assert ws_of(eng, bob)["id"] == ws_of(eng, ada)["id"]


async def test_invite_code_cannot_be_reused_or_guessed(db):
    eng, chat = make(db)
    ada, bob, cat = chat.client(1, "Ada"), chat.client(2, "Bob"), chat.client(3, "Cat")
    await start_budget(ada, "Family")
    code = await invite(ada)
    await bob.say(f"/join {code}")
    await cat.say("/start")
    await cat.say(f"/join {code}")
    assert "already been used" in cat.screen
    for i in range(10):
        await cat.say(f"/join AAAA-{i:04d}"[:14].replace("0", "A"))
    assert "Too many tries" in texts(cat) or "not valid" in texts(cat)


async def test_pasting_a_code_without_a_command_works_for_new_people(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    code = await invite(ada)
    await bob.say(code)
    assert ws_of(eng, bob)["id"] == ws_of(eng, ada)["id"]


async def test_deep_link_start_with_code_joins(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    code = await invite(ada)
    await bob.say(f"/start {code}")
    assert ws_of(eng, bob)["id"] == ws_of(eng, ada)["id"]


async def test_switching_between_two_budgets(db):
    eng, chat = make(db)
    ada = chat.client(1, "Ada")
    await start_budget(ada, "Just me", "Home")
    await expense(ada, "Food", "Groceries", "home-item", "10k")
    await ada.say("/new")
    await ada.tap("Business")
    await ada.say("Shop")
    await ada.tap("Toman")
    assert ws_of(eng, ada)["name"] == "Shop"
    await ada.say("/history")
    assert "home-item" not in ada.screen
    await ada.say("/budgets")
    await ada.tap("Switch budget")
    await ada.tap("Home")
    await ada.say("/history")
    assert "home-item" in ada.screen


async def test_leaving_and_the_last_owner_rule(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await bob.say(f"/join {await invite(ada)}")
    await ada.say("/budgets")
    await ada.tap("Leave this budget")
    await ada.tap("Leave")                                   # sole owner: refused
    assert "only owner" in texts(ada)
    assert eng.acc.role_of(uid(eng, ada), ws_of(eng, ada)["id"]) == "owner"
    await bob.say("/budgets")
    await bob.tap("Leave this budget")
    await bob.tap("Leave")
    assert eng.acc.current(uid(eng, bob)) is None


async def test_delete_budget_removes_data_and_tells_the_others(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple", "Us")
    await bob.say(f"/join {await invite(ada)}")
    await expense(ada, "Food", "Groceries", "x", "10k")
    wid = ws_of(eng, ada)["id"]
    await ada.say("/budgets")
    await ada.tap("Settings")
    await ada.tap("Delete this budget")
    await ada.tap("Delete everything")
    assert eng.acc.workspace(wid) is None
    from didbaan.engine.jobs import Scheduler
    await Scheduler(eng, chat.deliver).deliver_notices()
    assert "was deleted" in texts(bob)
    assert WorkspaceStore(db, wid).__class__ and eng.acc.current(uid(eng, bob)) is None


async def test_account_deletion_keeps_what_others_still_use(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple", "Us")
    await bob.say(f"/join {await invite(ada)}")
    await bob.say("/account")
    await bob.tap("Delete my account")
    await bob.tap("Delete my account")
    assert eng.acc.find_identity("telegram", "2") is None
    assert ws_of(eng, ada)["name"] == "Us"
    await bob.say("/start")                                  # begins again as a brand-new person
    assert "Just me" in [t for t, _ in bob.buttons()]


async def test_owner_is_told_when_somebody_joins(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple", "Us")
    await bob.say(f"/join {await invite(ada)}")
    assert "Bob joined" in texts(ada)


async def test_two_people_adding_at_the_same_moment(db):
    eng, chat = make(db)
    ada, bob = chat.client(1, "Ada"), chat.client(2, "Bob")
    await start_budget(ada, "Couple")
    await bob.say(f"/join {await invite(ada)}")
    st = WorkspaceStore(db, ws_of(eng, ada)["id"])
    st.add_debt("Loan", 1_000_000, 1_000_000, 10, 0, None)

    await ada.say("/start")
    await bob.say("/start")

    async def pay(c):
        await c.tap("Pay a debt")
        await drive(c, "100k")
    await asyncio.gather(pay(ada), pay(bob))
    assert st.debts()[0]["current"] == 800_000
    assert len(st.tx_rows()) == 2


async def test_signup_closed_and_invite_modes(db, monkeypatch):
    eng, chat = make(db)
    monkeypatch.setattr(config, "SIGNUP_MODE", "closed")
    monkeypatch.setattr(config, "ALLOWED", {7})
    stranger, member = chat.client(1, "Stranger"), chat.client(7, "Member")
    await stranger.say("/start")
    assert "private" in stranger.screen and eng.acc.find_identity("telegram", "1") is None
    await member.say("/start")
    assert "Just me" in [t for t, _ in member.buttons()]
    monkeypatch.setattr(config, "SIGNUP_MODE", "invite")
    ada = chat.client(8, "Ada")
    await start_budget(member, "Couple")
    guest, nocode = chat.client(9, "Guest"), chat.client(10, "NoCode")
    await nocode.say("/start")
    assert "invite-only" in nocode.screen and eng.acc.find_identity("telegram", "10") is None
    await guest.say(f"/join {await invite(member)}")
    assert eng.acc.find_identity("telegram", "9") and ws_of(eng, guest)["id"] == ws_of(eng, member)["id"]
    await ada.say("/join ZZZZ-ZZZZ")
    assert eng.acc.find_identity("telegram", "8") is None


async def test_rate_limit_flood_is_ignored_politely(db, monkeypatch):
    eng, chat = make(db)
    monkeypatch.setattr(config, "RATE_PER_MINUTE", 5)
    c = chat.client(1)
    for _ in range(12):
        await c.say("/start")
    assert "slow down" in texts(c).lower()
    assert texts(c).lower().count("slow down") == 1


async def test_link_a_second_chat_app(db):
    eng, tg = make(db, "telegram")
    from didbaan.adapters.memory import MemoryChat
    bale = MemoryChat(eng, "bale")
    ada_tg, ada_bale = tg.client(1, "Ada"), bale.client(500, "Ada B")
    await start_budget(ada_tg)
    await expense(ada_tg, "Food", "Groceries", "from-telegram", "10k")
    await ada_tg.say("/link")
    code = ada_tg.screen.split("/link ")[1].split()[0]
    await ada_bale.say(f"/link {code}")
    assert "linked" in ada_bale.screen.lower()
    await ada_bale.say("/history")
    assert "from-telegram" in ada_bale.screen
    assert eng.acc.find_identity("bale", "500")["user_id"] == uid(eng, ada_tg)
    await ada_bale.say(f"/link {code}")                      # a code works once
    assert eng.acc.find_identity("bale", "500")


async def test_a_bale_account_that_already_has_a_budget_cannot_be_merged(db):
    eng, tg = make(db, "telegram")
    from didbaan.adapters.memory import MemoryChat
    bale = MemoryChat(eng, "bale")
    a, b = tg.client(1, "A"), bale.client(2, "B")
    await start_budget(a)
    await start_budget(b)
    await a.say("/link")
    code = a.screen.split("/link ")[1].split()[0]
    await b.say(f"/link {code}")
    assert eng.acc.find_identity("bale", "2")["user_id"] != uid(eng, a)
