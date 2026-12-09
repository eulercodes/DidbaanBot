import reports


def test_month_summary_adds_up(snap):
    s = reports.month_summary(snap, "1405-09")
    assert s["income"] > 0
    assert round(s["net"]) == round(sum(t["amount"] for t in snap["txs"] if t["date"].startswith("1405-09")))


def test_debt_budget_counts_debt_payments(snap):
    usage = {u["cat"]: u for u in reports.month_summary(snap, "1405-09")["usage"]}
    assert usage["Debt"]["actual"] == 2_500_000            # regression: a budget row called "Debt Payments" never matched
    assert usage["Debt"]["type"] == "Debt"


def test_safe_to_spend_ignores_debt_and_savings_budgets(snap, today):
    expense_cap = sum(abs(b["amount"]) for b in snap["budgets"] if b["cat"] not in ("Income", "Debt", "Savings"))
    assert reports.safe_to_spend(snap, today)["cap"] == expense_cap


def test_balance_carries_over(snap):
    assert reports.balance_at(snap, "1405-09", opening=None) is None or reports.OPENING is not None
    total = sum(t["amount"] for t in snap["txs"])
    reports.set_opening(12_000_000 - total)
    try:
        assert round(reports.balance_at(snap)) == 12_000_000
        assert round(reports.month_summary(snap, "1405-09")["balance"]) == 12_000_000
        earlier = reports.month_summary(snap, "1405-07")["balance"]
        assert earlier != reports.month_summary(snap, "1405-09")["balance"]
    finally:
        reports.set_opening(None)
