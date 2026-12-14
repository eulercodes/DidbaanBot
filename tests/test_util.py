import pytest

from didbaan import util


@pytest.mark.parametrize("text,expected", [("150k", 150000), ("1.5m", 1500000), ("12,000", 12000),
                                           ("۱۵۰۰۰", 15000), ("abc", None)])
def test_parse_amount(text, expected):
    assert util.parse_amount(text) == expected


def test_money_formatting():
    assert util.money(1234567) == "1,234,567"


def test_full_jalali_date_is_kept():
    assert util.parse_date("1405-09-08") == "1405-09-08"
