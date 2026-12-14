"""Deterministic demo data in the exact shape of WorkspaceStore.snapshot(). Used by the tests and by scripts/make_screenshots.py.

Categories, budgets, debts and goals come from the old (v3) sheet template kept as a test fixture; the entries are generated (seeded), so nothing
here is anyone's real data."""
import random
from pathlib import Path

import openpyxl

TEMPLATE = Path(__file__).resolve().parent / "fixtures" / "DidbaanBot_Template_v3.xlsx"      # the old Google Sheet template
TODAY = (1405, 9, 15)          # the demo "today" (Jalali)
MONTHS = ["1405-05", "1405-06", "1405-07", "1405-08", "1405-09"]


def _template():
    return openpyxl.load_workbook(TEMPLATE, data_only=True)


def categories(wb=None):
    ws = (wb or _template())["Categories"]
    out = []
    for r in range(4, ws.max_row + 1):
        if ws.cell(r, 1).value and ws.cell(r, 2).value:
            out.append({"row": r, "cat": str(ws.cell(r, 1).value), "sub": str(ws.cell(r, 2).value),
                        "color": str(ws.cell(r, 3).value or "").lstrip("#"), "type": str(ws.cell(r, 4).value or "")})
    return out


def snapshot(seed=7):
    wb = _template()
    rnd = random.Random(seed)
    cats = categories(wb)
    type_of = {c["sub"]: c["type"] for c in cats}
    txs = []

    def add(month, day, cat, sub, desc, amount):
        if month == MONTHS[-1] and day > TODAY[2]:
            return
        txs.append({"row": 4 + len(txs), "date": f"{month}-{day:02d}", "cat": cat, "sub": sub, "desc": desc,
                    "amount": float(amount), "type": type_of[sub]})

    for i, m in enumerate(MONTHS):
        add(m, 1, "Income", "Salary", "Monthly salary", 40_000_000 + 1_000_000 * (i % 2))
        if i in (1, 3):
            add(m, 12, "Income", "Freelance / Side Hustle", "Side project", rnd.choice([4, 6, 8]) * 1_000_000)
        add(m, 3, "Housing", "Rent / Mortgage", "Rent", -9_000_000)
        add(m, 6, "Housing", "Internet & Cable", "Internet", -400_000)
        for d in range(2, 29, 4):
            add(m, d, "Food", "Groceries", rnd.choice(["Supermarket", "Fruit shop", "Bakery"]), -rnd.randint(250, 900) * 1000)
        for d in range(1, 29, 3):
            add(m, d, "Food", "Coffee Shops & Cafes", "Coffee", -rnd.randint(90, 180) * 1000)
        for d in range(4, 29, 5):
            add(m, d, "Transport", "Rideshare & Taxis", "Taxi", -rnd.randint(120, 400) * 1000)
        add(m, 9, "Entertainment", "Subscriptions & Streaming", "Streaming", -300_000)
        add(m, 14, "Health", "Pharmacy & Medications", "Pharmacy", -rnd.randint(150, 600) * 1000)
        if i % 2 == 0:
            add(m, 18, "Shopping", "Clothing & Apparel", "Clothes", -rnd.randint(800, 1800) * 1000)
        add(m, 5, "Debt", "Personal Loan Payment", "Personal loan", -2_500_000)
        add(m, 7, "Savings", "Emergency Fund", "Emergency fund", -3_000_000)
    txs.sort(key=lambda t: (t["date"], t["row"]))
    for i, t in enumerate(txs):
        t["row"] = 4 + i

    ws = wb["Budget Setup"]
    budgets = []
    for r in range(5, ws.max_row + 1):
        if str(ws.cell(r, 1).value or "").upper().startswith("TOTAL"):
            break
        if ws.cell(r, 1).value:
            name = str(ws.cell(r, 1).value)
            budgets.append({"row": r, "cat": name, "label": name, "amount": float(ws.cell(r, 3).value or 0)})
    ws = wb["Debt Tracker"]
    debts = []
    for r in range(4, ws.max_row + 1):
        if str(ws.cell(r, 1).value or "").upper() == "TOTAL":
            break
        if ws.cell(r, 1).value:
            debts.append({"row": r, "name": str(ws.cell(r, 1).value), "original": float(ws.cell(r, 2).value or 0),
                          "current": float(ws.cell(r, 3).value or 0), "minpay": float(ws.cell(r, 4).value or 0),
                          "rate": float(ws.cell(r, 5).value or 0), "due": int(ws.cell(r, 9).value or 0) or None})
    ws = wb["Goals"]
    goals = []
    for r in range(4, ws.max_row + 1):
        if ws.cell(r, 1).value:
            goals.append({"row": r, "name": str(ws.cell(r, 1).value), "target": float(ws.cell(r, 2).value or 0),
                          "current": float(ws.cell(r, 3).value or 0), "date": ws.cell(r, 4).value})
    return {"cats": cats, "txs": txs, "budgets": budgets, "debts": debts, "goals": goals, "bills": []}
