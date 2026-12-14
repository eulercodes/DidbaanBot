import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from didbaan.accounts import AccountError, can, hash_code, new_code, normalise_code, utcnow
from didbaan.models import Identity, Invite, LinkCode, Transaction
from didbaan.store import WorkspaceStore


def person(acc, n, name=None, platform="telegram"):
    u, i = acc.sign_up(platform, n, n, name or f"P{n}")
    return u["id"]


def test_code_format_and_hash():
    c = new_code()
    assert len(c) == 9 and c[4] == "-"
    assert hash_code(c) == hash_code(c.lower().replace("-", " "))
    assert normalise_code("ab-cd 12") == "ABCD12"


def test_roles_order():
    assert can("owner", "editor") and can("editor", "viewer") and not can("viewer", "editor") and not can(None, "viewer")


def test_sign_up_is_unique_per_platform_account(acc):
    u, i = acc.sign_up("telegram", 5, 5, "Ada")
    assert acc.find_identity("telegram", 5)["user_id"] == u["id"]
    assert acc.find_identity("bale", 5) is None
    with pytest.raises(Exception):
        acc.sign_up("telegram", 5, 5, "Ada again")


def test_create_workspace_sets_owner_and_active(acc):
    u = person(acc, 1)
    w = acc.create_workspace(u, "  Home  ", "couple", "USD")
    assert w["name"] == "Home" and w["role"] == "owner"
    cur = acc.current(u)
    assert cur["id"] == w["id"] and cur["role"] == "owner" and cur["currency"] == "USD"
    assert acc.members(w["id"])[0]["name"] == "P1"


def test_default_name_and_unknown_kind(acc):
    u = person(acc, 1)
    assert acc.create_workspace(u, "", "family")["name"] == "Family budget"
    with pytest.raises(AccountError):
        acc.create_workspace(u, "x", "nonsense")


def test_workspace_limit(acc, monkeypatch):
    from didbaan import config
    monkeypatch.setattr(config, "MAX_WORKSPACES_PER_USER", 2)
    u = person(acc, 1)
    acc.create_workspace(u, "a")
    acc.create_workspace(u, "b")
    with pytest.raises(AccountError):
        acc.create_workspace(u, "c")


def test_invite_flow_couple(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Us", "couple")
    code = acc.create_invite(w["id"], a)
    assert acc.invite_preview(code)["name"] == "Us"
    joined = acc.redeem_invite(b, code.lower())
    assert joined["role"] == "editor" and acc.current(b)["id"] == w["id"]
    assert {m["name"] for m in acc.members(w["id"])} == {"P1", "P2"}
    with pytest.raises(AccountError, match="already been used"):
        acc.redeem_invite(person(acc, 3), code)


def test_invite_for_a_full_couple_is_refused(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Us", "couple")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))
    with pytest.raises(AccountError, match="full"):
        acc.create_invite(w["id"], a)


def test_personal_budget_cannot_be_shared_until_converted(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Mine", "personal")
    with pytest.raises(AccountError, match="full"):
        acc.create_invite(w["id"], a)
    acc.update_workspace(w["id"], a, kind="couple")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))


def test_only_owners_invite_and_manage(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a, role="editor"))
    with pytest.raises(AccountError):
        acc.create_invite(w["id"], b)
    with pytest.raises(AccountError):
        acc.set_role(w["id"], b, a, "viewer")
    with pytest.raises(AccountError):
        acc.update_workspace(w["id"], b, name="Hijack")
    with pytest.raises(AccountError):
        acc.delete_workspace(w["id"], b)
    with pytest.raises(AccountError):
        acc.remove_member(w["id"], b, a)


@pytest.mark.parametrize("why", ["expired", "revoked", "unknown"])
def test_bad_invites(acc, why):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    code = acc.create_invite(w["id"], a)
    if why == "expired":
        with acc.db.session() as s:
            s.execute(update(Invite).values(expires_at=utcnow() - timedelta(days=1)))
    elif why == "revoked":
        assert acc.revoke_invites(w["id"], a) == 1
    else:
        code = "ZZZZ-ZZZZ"
    assert acc.invite_preview(code) is None
    with pytest.raises(AccountError, match="not valid"):
        acc.redeem_invite(b, code)


def test_invite_codes_are_stored_hashed(acc):
    a = person(acc, 1)
    w = acc.create_workspace(a, "Fam", "family")
    code = acc.create_invite(w["id"], a)
    with acc.db.session() as s:
        inv = s.scalars(select(Invite)).one()
    assert normalise_code(code) not in inv.code_hash and inv.code_hash == hash_code(code)


def test_redeeming_twice_by_same_person(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a, max_uses=3))
    with pytest.raises(AccountError, match="already in"):
        acc.redeem_invite(b, acc.create_invite(w["id"], a))
    assert len(acc.members(w["id"])) == 2


def test_last_place_is_not_oversold_under_concurrency(acc):
    a = person(acc, 1)
    w = acc.create_workspace(a, "Team", "business")
    code = acc.create_invite(w["id"], a, max_uses=1)
    people = [person(acc, 10 + i) for i in range(6)]
    ok, bad = [], []

    def go(u):
        try:
            acc.redeem_invite(u, code)
            ok.append(u)
        except AccountError:
            bad.append(u)

    ts = [threading.Thread(target=go, args=(u,)) for u in people]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(ok) == 1 and len(bad) == 5
    assert len(acc.members(w["id"])) == 2


def test_last_owner_is_protected(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))
    with pytest.raises(AccountError, match="at least one owner"):
        acc.set_role(w["id"], a, a, "editor")
    with pytest.raises(AccountError, match="only owner"):
        acc.remove_member(w["id"], a, a)
    acc.set_role(w["id"], a, b, "owner")
    acc.set_role(w["id"], a, a, "editor")           # now fine
    acc.remove_member(w["id"], a, a)                # leaving
    assert [m["name"] for m in acc.members(w["id"])] == ["P2"]
    assert acc.current(a) is None


def test_removed_member_loses_access_to_data(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))
    assert acc.role_of(b, w["id"]) == "editor"
    acc.remove_member(w["id"], a, b)
    assert acc.role_of(b, w["id"]) is None
    with pytest.raises(AccountError):
        acc.set_active(b, w["id"])


def test_switching_workspaces(acc):
    a = person(acc, 1)
    w1 = acc.create_workspace(a, "One")
    w2 = acc.create_workspace(a, "Two")
    assert acc.current(a)["id"] == w2["id"]
    acc.set_active(a, w1["id"])
    assert acc.current(a)["id"] == w1["id"]
    assert [m["name"] for m in acc.memberships(a)] == ["One", "Two"]
    stranger = person(acc, 2)
    with pytest.raises(AccountError):
        acc.set_active(stranger, w1["id"])


def test_current_repairs_a_dangling_active_workspace(acc):
    a = person(acc, 1)
    w1 = acc.create_workspace(a, "One")
    w2 = acc.create_workspace(a, "Two")
    acc.delete_workspace(w2["id"], a)
    assert acc.current(a)["id"] == w1["id"]


def test_delete_workspace_removes_all_its_data(acc):
    a = person(acc, 1)
    w = acc.create_workspace(a, "One")
    st = WorkspaceStore(acc.db, w["id"])
    st.add_entry("1405-09-15", "Food", "Groceries", "x", -1, by=a)
    st.add_debt("L", 1, 1, 1, 0, None)
    acc.delete_workspace(w["id"], a)
    with acc.db.session() as s:
        assert s.scalars(select(Transaction)).all() == []
    assert acc.memberships(a) == []


def test_kind_change_checks_member_limit(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))
    acc.update_workspace(w["id"], a, kind="couple")
    c = person(acc, 3)
    w2 = acc.create_workspace(c, "Team", "business")
    for n in (4, 5):
        acc.redeem_invite(person(acc, n), acc.create_invite(w2["id"], c))
    with pytest.raises(AccountError, match="Remove some first"):
        acc.update_workspace(w2["id"], c, kind="couple")


def test_link_second_platform(acc):
    a = person(acc, 1)
    code = acc.create_link_code(a)
    u, ident = acc.link_identity("bale", 777, 777, "Ada on Bale", code)
    assert u["id"] == a and acc.find_identity("bale", 777)["user_id"] == a
    with pytest.raises(AccountError):
        acc.link_identity("bale", 778, 778, "x", code)           # a code works once


def test_link_refuses_existing_accounts_and_second_chat_of_same_platform(acc):
    a = person(acc, 1)
    person(acc, 2, platform="bale")
    code = acc.create_link_code(a)
    with pytest.raises(AccountError, match="cannot be merged"):
        acc.link_identity("bale", 2, 2, "B", code)
    with pytest.raises(AccountError, match="already has a telegram"):
        acc.link_identity("telegram", 99, 99, "x", code)


def test_link_code_expires(acc):
    a = person(acc, 1)
    code = acc.create_link_code(a)
    with acc.db.session() as s:
        s.execute(update(LinkCode).values(expires_at=utcnow() - timedelta(hours=1)))
    with pytest.raises(AccountError, match="not valid"):
        acc.link_identity("bale", 5, 5, "x", code)


def test_new_link_code_replaces_the_old_one(acc):
    a = person(acc, 1)
    old = acc.create_link_code(a)
    new = acc.create_link_code(a)
    with pytest.raises(AccountError):
        acc.link_identity("bale", 5, 5, "x", old)
    acc.link_identity("bale", 5, 5, "x", new)


def test_delete_user_rules(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))
    with pytest.raises(AccountError, match="only owner"):
        acc.delete_user(a)
    acc.delete_user(b)                                    # a plain member may go
    assert [m["name"] for m in acc.members(w["id"])] == ["P1"]
    solo = acc.create_workspace(a, "Solo", "personal")
    acc.delete_user(a)                                    # now alone everywhere: all of it goes
    assert acc.find_identity("telegram", 1) is None
    assert acc.workspace(solo["id"]) is None and acc.workspace(w["id"]) is None


def test_identity_rows_are_removed_with_the_user(acc):
    a = person(acc, 1)
    acc.delete_user(a)
    with acc.db.session() as s:
        assert s.scalars(select(Identity)).all() == []


def test_unlink_keeps_at_least_one_chat(acc):
    a = person(acc, 1)
    with pytest.raises(AccountError):
        acc.unlink_identity(a, acc.identities_of(a)[0]["id"])
    acc.link_identity("bale", 9, 9, "x", acc.create_link_code(a))
    bale = next(i for i in acc.identities_of(a) if i["platform"] == "bale")
    acc.unlink_identity(a, bale["id"])
    assert len(acc.identities_of(a)) == 1


def test_session_roundtrip_with_tuples_and_sets(acc):
    a = person(acc, 1)
    data = {"flow": {"opts": [("x", ("amt", 5))], "pre": {"a", "b"}, "h": {("Food", "G"): 2}}}
    acc.save_session(a, data)
    assert acc.load_session(a) == data
    acc.save_session(a, {})
    assert acc.load_session(a) == {}


def test_recipients_pick_latest_chat_and_honour_switches(acc):
    a, b = person(acc, 1), person(acc, 2)
    w = acc.create_workspace(a, "Fam", "family")
    acc.redeem_invite(b, acc.create_invite(w["id"], a))
    acc.link_identity("bale", 50, 50, "x", acc.create_link_code(a))
    bale = acc.find_identity("bale", 50)
    acc.touch(bale["id"])
    r = {x["user"]["id"]: x["identity"]["platform"] for x in acc.recipients(w["id"])}
    assert r == {a: "bale", b: "telegram"}
    acc.update_settings(b, reminders=False)
    assert [x["user"]["id"] for x in acc.recipients(w["id"], "reminders")] == [a]


def test_rate_limit_window(acc):
    assert all(acc.rate_hit("k", 3, 60) for _ in range(3))
    assert not acc.rate_hit("k", 3, 60)
    assert acc.rate_hit("other", 3, 60)


def test_kv_update(acc):
    acc.kv_update("n", lambda v: {"c": v.get("c", 0) + 1}, {})
    acc.kv_update("n", lambda v: {"c": v.get("c", 0) + 1}, {})
    assert acc.kv_get("n") == {"c": 2}


def test_stats_have_counts_only(acc):
    person(acc, 1)
    assert set(acc.stats()) == {"users", "identities", "workspaces", "entries"}


def test_session_codec_keeps_counters():
    from collections import Counter, defaultdict

    from didbaan.engine.codec import dumps, loads
    d = defaultdict(Counter)
    d[("Food", "Groceries")]["bread"] += 2
    data = {"hist": {"cats": Counter({"Food": 3}), "descs": d}}
    back = loads(dumps(data))
    assert isinstance(back["hist"]["cats"], Counter) and back["hist"]["cats"].most_common(1) == [("Food", 3)]
    assert back["hist"]["descs"][("Food", "Groceries")].most_common(1) == [("bread", 2)]
    assert back["hist"]["descs"][("x", "y")] == Counter()           # still a defaultdict
