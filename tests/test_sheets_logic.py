import pytest

from sheets import match_category, same_item

CATS = ["Income", "Debt", "Savings", "Family & Pets", "Other"]


@pytest.mark.parametrize("label,expected", [("Debt", "Debt"), ("Debt Payments", "Debt"), ("debt payment", "Debt"),
                                            ("Savings plan", "Savings"), ("Family & Pets", "Family & Pets"),
                                            ("Mystery", None)])
def test_match_category(label, expected):
    assert match_category(label, CATS) == expected


def test_same_item_prefers_row_over_name():
    debts = [{"row": 7, "name": "Kasra Loan"}, {"row": 14, "name": "Kasra Loan"}]
    assert same_item(debts, {"row": 14, "name": "Kasra Loan"})["row"] == 14
    assert same_item(debts, {"row": 99, "name": "Kasra Loan"})["row"] == 7      # rows moved: fall back to the name
    assert same_item(debts, {"row": 7, "name": "Nope"}) is None
