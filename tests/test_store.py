import pytest

from didbaan.store import StoreError, WorkspaceStore, match_category, same_item

CATS = ["Income", "Debt", "Savings", "Family & Pets", "Other"]


@pytest.mark.parametrize("label,expected", [("Debt", "Debt"), ("Debt Payments", "Debt"), ("debt payment", "Debt"),
                                            ("Savings plan", "Savings"), ("Family & Pets", "Family & Pets"),
                                            ("Mystery", None)])
def test_match_category(label, expected):
    assert match_category(label, CATS) == expected


def test_same_item_prefers_id_over_name():
    debts = [{"row": 7, "name": "Kasra Loan"}, {"row": 14, "name": "Kasra Loan"}]
    assert same_item(debts, {"row": 14, "name": "Kasra Loan"})["row"] == 14
    assert same_item(debts, {"row": 99, "name": "Kasra Loan"})["row"] == 7
    assert same_item(debts, {"row": 7, "name": "Nope"}) is None


@pytest.fixture
def ws(acc):
    u, _ = acc.sign_up("telegram", 1, 1, "Ada")
    w = acc.create_workspace(u["id"], "Home", "personal")
    return WorkspaceStore(acc.db, w["id"]), u["id"], acc


def test_new_workspace_is_seeded(ws):
    st, _, _ = ws
    cats = st.categories()
    assert {c["cat"] for c in cats} >= {"Income", "Housing", "Food", "Debt", "Savings", "Other"}
    assert cats[-1]["cat"] == "Other"
    b = {x["cat"]: x for x in st.budgets()}
    assert b["Debt"]["auto"] == "debt_min" and b["Income"]["amount"] == 0


def test_entry_roundtrip_and_type(ws):
    st, uid, _ = ws
    r = st.add_entry("1405-09-15", "Food", "Groceries", "Bread", -120000, by=uid)
    txs = st.tx_rows()
    assert txs == [{"row": r["id"], "date": "1405-09-15", "cat": "Food", "sub": "Groceries", "desc": "Bread",
                    "amount": -120000.0, "type": "Expense", "by": "Ada"}]


def test_entries_are_sorted_by_date_not_insert_order(ws):
    st, uid, _ = ws
    st.add_entry("1405-09-20", "Food", "Groceries", "b", -2, by=uid)
    st.add_entry("1405-09-01", "Food", "Groceries", "a", -1, by=uid)
    assert [t["desc"] for t in st.tx_rows()] == ["a", "b"]


@pytest.mark.parametrize("date", ["1405-13-01", "1405-12-30", "abc", "1405-00-10"])
def test_bad_dates_are_refused(ws, date):
    st, uid, _ = ws
    with pytest.raises(StoreError):
        st.add_entry(date, "Food", "Groceries", "", -1, by=uid)


@pytest.mark.parametrize("amount", [0, float("nan"), float("inf"), 1e16, "x"])
def test_bad_amounts_are_refused(ws, amount):
    st, uid, _ = ws
    with pytest.raises(StoreError):
        st.add_entry("1405-09-15", "Food", "Groceries", "", amount, by=uid)


def test_debt_payment_moves_balance_and_undo_restores_it(ws):
    st, uid, _ = ws
    st.add_debt("Loan", 1000, 800, 100, 0.1, 5)
    d = st.debts()[0]
    r = st.add_entry("1405-09-15", "Debt", "Personal Loan Payment", "Loan", -300, by=uid, source="bot", debt=(d, 300))
    assert st.debts()[0]["current"] == 500
    assert r["side"]["old"] == 800
    st.undo_entry(r["id"])
    assert st.debts()[0]["current"] == 800
    assert st.tx_rows() == []


def test_debt_balance_never_goes_below_zero(ws):
    st, uid, _ = ws
    st.add_debt("Loan", 1000, 100, 100, 0, None)
    st.add_entry("1405-09-15", "Debt", "Personal Loan Payment", "", -500, by=uid, debt=(st.debts()[0], 500))
    assert st.debts()[0]["current"] == 0


def test_goal_saving_and_undo(ws):
    st, uid, _ = ws
    st.add_goal("Trip", 1000, 100, "1406-01-01")
    g = st.goals()[0]
    assert g["date"] == "1406-01-01"
    r = st.add_entry("1405-09-15", "Savings", "Emergency Fund", "Trip", -200, by=uid, goal=(g, 200))
    assert st.goals()[0]["current"] == 300
    st.undo_entry(r["id"])
    assert st.goals()[0]["current"] == 100


def test_atomic_entry_and_balance(ws):
    """A failing entry must not leave the debt balance changed."""
    st, uid, _ = ws
    st.add_debt("Loan", 1000, 800, 100, 0, None)
    with pytest.raises(StoreError):
        st.add_entry("1405-02-31x", "Debt", "Personal Loan Payment", "", -300, by=uid, debt=(st.debts()[0], 300))
    assert st.debts()[0]["current"] == 800


def test_auto_debt_budget_follows_unpaid_debts(ws):
    st, uid, _ = ws
    st.add_debt("A", 100, 100, 10, 0, None)
    st.add_debt("B", 100, 0, 99, 0, None)
    debt = next(b for b in st.budgets() if b["cat"] == "Debt")
    assert debt["amount"] == -10
    assert st.budget_is_auto(debt["row"])
    st.set_budget(debt["row"], "Debt", 50)
    assert not st.budget_is_auto(debt["row"])
    assert next(b for b in st.budgets() if b["cat"] == "Debt")["amount"] == -50


def test_budget_sign_convention(ws):
    st, _, _ = ws
    rows = {b["cat"]: b for b in st.budgets()}
    st.set_budget(rows["Income"]["row"], "Income", 500)
    st.set_budget(rows["Food"]["row"], "Food", 200)
    now = {b["cat"]: b["amount"] for b in st.budgets()}
    assert now["Income"] == 500 and now["Food"] == -200


def test_add_sub_and_category_ordering(ws):
    st, _, _ = ws
    color = st.add_sub("Food", "Snacks")
    assert len(color) == 6
    cats = st.categories()
    food = [c["sub"] for c in cats if c["cat"] == "Food"]
    assert food[-1] == "Snacks"
    with pytest.raises(StoreError):
        st.add_sub("Food", "snacks")
    with pytest.raises(StoreError):
        st.add_sub("Nope", "x")
    st.add_category("Pets", "Vet", 300)
    names = [c["cat"] for c in st.categories()]
    assert names.index("Pets") == names.index("Other") - 1
    b = [x["cat"] for x in st.budgets()]
    assert b.index("Pets") == b.index("Other") - 1
    assert next(x for x in st.budgets() if x["cat"] == "Pets")["amount"] == -300
    with pytest.raises(StoreError):
        st.add_category("pets", "x", 1)


def test_bills(ws):
    st, _, _ = ws
    st.add_bill("Rent", 5, 1000)
    b = st.bills()[0]
    assert (b["name"], b["due"], b["paid"]) == ("Rent", 5, False)
    st.mark_bill(b["row"], True)
    assert st.bills()[0]["paid"]
    st.reset_bills()
    assert not st.bills()[0]["paid"]


def test_delete_entry_keeps_balances(ws):
    st, uid, _ = ws
    st.add_debt("Loan", 1000, 800, 100, 0, None)
    r = st.add_entry("1405-09-15", "Debt", "Personal Loan Payment", "", -300, by=uid, debt=(st.debts()[0], 300))
    st.delete_entry(r["id"])
    assert st.debts()[0]["current"] == 500
    with pytest.raises(StoreError):
        st.delete_entry(r["id"])


def test_last_undoable_is_per_person(ws):
    st, uid, acc = ws
    other, _ = acc.sign_up("telegram", 2, 2, "Bob")
    st.add_entry("1405-09-15", "Food", "Groceries", "mine", -1, by=uid)
    st.add_entry("1405-09-15", "Food", "Groceries", "his", -1, by=other["id"])
    assert st.last_undoable(uid)["desc"] == "mine"
    assert st.last_undoable(other["id"])["desc"] == "his"


def test_import_entries_cannot_be_undone_with_undo(ws):
    st, uid, _ = ws
    st.add_entry("1405-09-15", "Food", "Groceries", "x", -1, by=uid, source="import")
    assert st.last_undoable(uid) is None


def test_snapshot_shape_matches_what_reports_expect(ws):
    st, uid, _ = ws
    st.add_entry("1405-09-15", "Food", "Groceries", "x", -5, by=uid)
    s = st.snapshot()
    assert set(s) == {"cats", "txs", "budgets", "debts", "goals", "bills", "opening"}
    assert st.snapshot(light=True)["debts"] == []
    st.set_opening(1000)
    assert st.snapshot()["opening"] == 1000


def test_workspaces_are_isolated(acc):
    a, _ = acc.sign_up("telegram", 1, 1, "A")
    b, _ = acc.sign_up("telegram", 2, 2, "B")
    wa = acc.create_workspace(a["id"], "A", "personal")
    wb = acc.create_workspace(b["id"], "B", "personal")
    sa, sb = WorkspaceStore(acc.db, wa["id"]), WorkspaceStore(acc.db, wb["id"])
    sa.add_entry("1405-09-15", "Food", "Groceries", "secret", -9, by=a["id"])
    sa.add_debt("Loan", 1, 1, 1, 0, None)
    sa.add_bill("Bill", 1, 1)
    assert sb.tx_rows() == [] and sb.debts() == [] and sb.bills() == []
    tx_id = sa.tx_rows()[0]["row"]
    with pytest.raises(StoreError):
        sb.delete_entry(tx_id)                      # another workspace's row id is not reachable
    with pytest.raises(StoreError):
        sb.undo_entry(tx_id)
    with pytest.raises(StoreError):
        sb.mark_bill(sa.bills()[0]["row"])
    assert len(sa.tx_rows()) == 1


def test_integrity_reports_orphans(ws):
    st, uid, _ = ws
    st.add_entry("1405-09-15", "Gone", "Away", "x", -1, by=uid)
    assert any("Gone / Away" in i for i in st.integrity())


def test_export_all_contains_everything(ws):
    st, uid, _ = ws
    st.add_entry("1405-09-15", "Food", "Groceries", "x", -5, by=uid)
    e = st.export_all()
    assert len(e["entries"]) == 1 and e["workspace"]["name"] == "Home" and e["categories"]


def test_payments_in_month_for_reminders(ws):
    st, uid, _ = ws
    st.add_debt("Loan", 1000, 800, 100, 0, 5)
    st.add_entry("1405-09-05", "Debt", "Personal Loan Payment", "", -100, by=uid, debt=(st.debts()[0], 100))
    assert st.debts_paid_in("1405-09") == {"Loan"}
    assert st.debts_paid_in("1405-08") == set()


def test_concurrent_debt_payments_never_lose_an_update(ws):
    """Regression: on SQLite two people paying the same debt at once could both read the old balance."""
    import threading
    st, uid, _ = ws
    st.add_debt("Loan", 10_000, 10_000, 1, 0, None)
    errors = []

    def pay():
        try:
            for _ in range(5):
                st.add_entry("1405-09-15", "Debt", "Personal Loan Payment", "", -100, by=uid, debt=(st.debts()[0], 100))
        except Exception as e:                       # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=pay) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    assert st.debts()[0]["current"] == 10_000 - 6 * 5 * 100
    assert len(st.tx_rows()) == 30
