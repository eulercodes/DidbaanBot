"""Moving a DidbaanBot 3.x sheet into the database."""
import json
from argparse import Namespace
from datetime import date

import pytest
from openpyxl import Workbook

from didbaan import legacy_import
from didbaan.accounts import Accounts
from didbaan.store import WorkspaceStore


def legacy_workbook(path):
    wb = Workbook()
    wb.remove(wb.active)
    cats = wb.create_sheet("Categories")
    cats.append(["title"]), cats.append([]), cats.append(["Category", "Sub-category", "Color (hex)", "Type"])
    for r in [("Income", "Salary", "#2E5EAA", "Income"), ("Food", "Groceries", "5B9C6E", "Expense"),
              ("Debt", "Car Loan Payment", "7B4FBF", "Debt"), ("Savings", "Trip", "1E9E8A", "Savings"),
              ("Other", "Miscellaneous", "6B7280", "Expense")]:
        cats.append(list(r))
    tx = wb.create_sheet("Transactions")
    tx.append(["title"]), tx.append([]), tx.append(["Date", "Month", "Category", "Sub-category", "Description", "Amount", "Type"])
    tx.append(["1405-09-01", "1405-09", "Income", "Salary", "pay", 50_000_000, "Income"])
    tx.append(["1405-09-02", "1405-09", "Food", "Groceries", "bread", -120_000, "Expense"])
    tx.append(["1405-09-03", "1405-09", "Debt", "Car Loan Payment", "loan", -1_000_000, ""])      # type missing: looked up
    tx.append(["1405-12-30", "", "Food", "Groceries", "bad date", -5, "Expense"])                 # 1405 is not a leap year
    tx.append(["1405-09-04", "", "Food", "Groceries", "zero", 0, "Expense"])
    tx.append([None, None, None, None, None, None, None])
    b = wb.create_sheet("Budget Setup")
    b.append(["t"]), b.append([]), b.append([]), b.append(["Category", "Type", "Monthly Budget"])
    for r in [("Income", "Income", 60_000_000), ("Food", "Expense", -10_000_000), ("Debt Payments", "Debt", -1_000_000),
              ("Savings", "Savings", -2_000_000), ("TOTAL", "", 0)]:
        b.append(list(r))
    d = wb.create_sheet("Debt Tracker")
    d.append(["t"]), d.append([]), d.append(["Debt Name", "Original", "Current", "Min", "Rate"])
    d.append(["Car loan", 20_000_000, 15_000_000, 1_000_000, 0.18, None, None, None, 12])
    d.append(["TOTAL", 20_000_000, 15_000_000, 1_000_000])
    g = wb.create_sheet("Goals")
    g.append(["t"]), g.append([]), g.append(["Goal", "Target", "Current", "Date"])
    g.append(["Trip", 30_000_000, 5_000_000, "1406-03-01"])
    dash = wb.create_sheet("Dashboard")
    for _ in range(49):
        dash.append([])
    dash.append([None, "Bill", None, "Due Day", "Amount", None, "Paid?", "Status"])
    dash.append([None, "Rent", None, 5, 12_000_000, None, "Yes"])
    dash.append([None, "Internet", None, 20, 500_000, None, "No"])
    dash.append([None, "Debt payoff plan"])
    wb.save(path)


def args(path, **kw):
    base = dict(xlsx=str(path), google=None, creds=None, owner="telegram:4242", name="Imported", kind="couple",
                currency="Toman", state=None, dry_run=False)
    base.update(kw)
    return Namespace(**base)


def run(db, monkeypatch, tmp_path, **kw):
    legacy_import.Database = lambda: db
    p = tmp_path / "old.xlsx"
    legacy_workbook(p)
    return legacy_import.run_import(args(p, **kw))


def test_import_brings_everything_across(db, monkeypatch, tmp_path, capsys):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"opening": 3_000_000}))
    assert run(db, monkeypatch, tmp_path, state=str(state)) == 0
    out = capsys.readouterr().out
    assert "entries     3" in out and "skipped     2" in out
    acc = Accounts(db)
    uid = acc.find_identity("telegram", "4242")["user_id"]
    ws = acc.memberships(uid)[0]
    assert ws["name"] == "Imported" and ws["kind"] == "couple" and ws["role"] == "owner"
    st = WorkspaceStore(db, ws["id"])
    txs = st.tx_rows()
    assert [(t["date"], t["sub"], t["amount"], t["type"]) for t in txs] == [
        ("1405-09-01", "Salary", 50_000_000.0, "Income"), ("1405-09-02", "Groceries", -120_000.0, "Expense"),
        ("1405-09-03", "Car Loan Payment", -1_000_000.0, "Debt")]
    assert {c["cat"] for c in st.categories()} == {"Income", "Food", "Debt", "Savings", "Other"}
    assert [c["color"] for c in st.categories()][0] == "2E5EAA"
    b = {x["cat"]: x for x in st.budgets()}
    assert b["Debt"]["auto"] == "debt_min" and b["Debt"]["amount"] == -1_000_000       # 'Debt Payments' matched 'Debt'
    assert b["Food"]["amount"] == -10_000_000 and "TOTAL" not in b
    assert st.debts()[0]["due"] == 12 and st.debts()[0]["current"] == 15_000_000
    assert st.goals()[0]["date"] == "1406-03-01"
    assert [(x["name"], x["due"], x["paid"]) for x in st.bills()] == [("Rent", 5, True), ("Internet", 20, False)]
    assert st.info()["opening"] == 3_000_000
    assert st.last_undoable(uid) is None                              # imported entries are not "undo last"


def test_dry_run_writes_nothing(db, monkeypatch, tmp_path, capsys):
    assert run(db, monkeypatch, tmp_path, dry_run=True) == 0
    assert "Dry run" in capsys.readouterr().out
    assert Accounts(db).find_identity("telegram", "4242") is None


def test_importing_twice_is_refused(db, monkeypatch, tmp_path):
    assert run(db, monkeypatch, tmp_path) == 0
    with pytest.raises(SystemExit):
        run(db, monkeypatch, tmp_path)
    uid = Accounts(db).find_identity("telegram", "4242")["user_id"]
    assert len(Accounts(db).memberships(uid)) == 1


def test_bad_owner_and_missing_source(db, tmp_path, capsys):
    assert legacy_import.run_import(args(tmp_path / "x.xlsx", owner="nonsense")) == 2
    assert legacy_import.run_import(args(None, xlsx=None)) == 2


def test_the_owner_finds_the_budget_when_they_first_write(db, monkeypatch, tmp_path):
    import asyncio

    from chat import make
    assert run(db, monkeypatch, tmp_path) == 0
    eng, chat = make(db)
    c = chat.client(4242, "Owner")
    asyncio.run(c.say("/start"))
    assert "Imported" in c.screen and ("Add expense", "act:expense") in c.buttons()
    assert date  # keep import used
