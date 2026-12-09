"""The shipped Google Sheet template must stay consistent with what the bot expects."""
import openpyxl
import pytest

from demo import TEMPLATE

SHEETS = ["Read Me", "Dashboard", "Transactions", "Categories", "Budget Setup", "Debt Tracker", "Goals", "_Calc"]
ERRORS = {"#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#N/A", "#NUM!", "#NULL!"}
NAMES = {"TxDate", "TxMonth", "TxCat", "TxSub", "TxAmt", "TxType", "CatList", "SubList", "TopCatList", "TypeList",
         "BudgetCat", "BudgetAmt", "SelMonth"}


@pytest.fixture(scope="module")
def wb():
    return openpyxl.load_workbook(TEMPLATE)


def test_sheets_and_named_ranges(wb):
    assert [w.title for w in wb.worksheets] == SHEETS
    assert set(wb.defined_names.keys()) == NAMES
    assert all("#REF!" not in d.attr_text for d in wb.defined_names.values())


def test_every_budget_row_is_a_category(wb):
    cats = {wb["Categories"].cell(r, 1).value for r in range(4, 200)} - {None}
    ws = wb["Budget Setup"]
    names = [ws.cell(r, 1).value for r in range(5, 18)]
    assert all(n in cats for n in names), [n for n in names if n not in cats]     # "Debt Payments" once broke this


def test_no_error_values_and_no_personal_entries():
    wb = openpyxl.load_workbook(TEMPLATE, data_only=True)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.value not in ERRORS, (ws.title, c.coordinate)
    tx = wb["Transactions"]
    described = [tx.cell(r, 5).value for r in range(4, 948) if tx.cell(r, 5).value]
    assert described and all(str(d).startswith("Example") for d in described)


def test_has_all_five_charts():
    import zipfile
    names = zipfile.ZipFile(TEMPLATE).namelist()
    assert len([n for n in names if n.startswith("xl/charts/chart")]) == 5
