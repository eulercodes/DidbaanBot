"""Moves the data of a DidbaanBot 3.x Google Sheet (live, or downloaded as .xlsx) into a budget in the database.

    python -m didbaan import-sheet --xlsx old.xlsx --owner telegram:123456 --name "Our budget" --state data/state.json
    python -m didbaan import-sheet --google SHEET_ID --creds credentials.json --owner telegram:123456

Nothing in the sheet is changed. The owner is created if they have not written to the bot yet (and then simply find their
budget when they do). A second person is added afterwards with the normal invitation. Run with --dry-run first: it reads
and counts everything and writes nothing.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete

from didbaan import config
from didbaan.accounts import Accounts
from didbaan.db import Database
from didbaan.models import Budget, Category, Transaction
from didbaan.store import StoreError, WorkspaceStore, match_category, to_date
from didbaan.util import norm, num, parse_due


@dataclass
class Report:
    counts: dict = field(default_factory=dict)
    skipped: list = field(default_factory=list)

    def skip(self, what, why):
        self.skipped.append(f"{what}: {why}")

    def text(self):
        lines = [f"  {k:<12}{v}" for k, v in self.counts.items()]
        if self.skipped:
            lines.append(f"  skipped     {len(self.skipped)} row(s):")
            lines += [f"    - {s}" for s in self.skipped[:25]]
            if len(self.skipped) > 25:
                lines.append(f"    ... and {len(self.skipped) - 25} more")
        return "\n".join(lines)


# -- reading ------------------------------------------------------------------------------------------------------------
def _pad(rows, n):
    return [list(r) + [""] * (n - len(r)) for r in rows]


def _clean(v):
    return "" if v is None else v


def read_xlsx(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)

    def block(name, first_row, ncols, last_col=None):
        if name not in wb.sheetnames:
            raise SystemExit(f"The workbook has no sheet called '{name}'. Is it a DidbaanBot sheet?")
        ws = wb[name]
        return [[_clean(c) for c in r] for r in ws.iter_rows(min_row=first_row, max_col=ncols, values_only=True)]

    return {"cats": block("Categories", 4, 4), "tx": block("Transactions", 4, 7), "budget": block("Budget Setup", 5, 3),
            "debts": block("Debt Tracker", 4, 9), "goals": block("Goals", 4, 4),
            "dash": block("Dashboard", 1, 8)}


def read_google(sheet_id, creds):
    try:
        import gspread
    except ImportError:
        raise SystemExit("Reading a live Google Sheet needs gspread: pip install 'gspread>=6'")
    gc = gspread.service_account(filename=creds)
    sh = gc.open_by_key(sheet_id)

    def block(name, rng):
        return [[_clean(c) for c in r] for r in sh.worksheet(name).get(rng, value_render_option="UNFORMATTED_VALUE")]
    return {"cats": block("Categories", "A4:D"), "tx": block("Transactions", "A4:G"),
            "budget": block("Budget Setup", "A5:C"), "debts": block("Debt Tracker", "A4:I"),
            "goals": block("Goals", "A4:D"), "dash": block("Dashboard", "A1:H90")}


# -- turning rows into what the store wants --------------------------------------------------------------------------------
def parse_bills(dash, report):
    """The bills table sits on the Dashboard between its 'Bill / Due' header and the 'Debt payoff' section."""
    rows = _pad(dash, 8)
    hdr = sec = None
    for i, r in enumerate(rows):
        label = str(r[1]).strip().lower()
        if hdr is None and label == "bill" and str(r[3]).strip().lower().startswith("due"):
            hdr = i
        elif hdr is not None and sec is None and "debt payoff" in label:
            sec = i
    if hdr is None:
        report.skip("bills", "no bills table found on the Dashboard")
        return []
    out = []
    for r in rows[hdr + 1:sec if sec is not None else hdr + 41]:
        if str(r[1]).strip():
            out.append({"name": str(r[1]).strip(), "due": parse_due(r[3]), "amount": num(r[4]),
                        "paid": str(r[6]).strip().lower() == "yes"})
    return out


def jalali_text(v):
    """A cell holding a date (text 'yyyy-mm-dd', or a real date) as Jalali text; '' when empty."""
    if v in ("", None):
        return ""
    if hasattr(v, "strftime"):
        from datetime import date

        from didbaan.util import g2j
        return g2j(date(v.year, v.month, v.day))
    return norm(str(v)).strip()


def build(data, report):
    cats = [{"cat": str(r[0]).strip(), "sub": str(r[1]).strip(), "color": str(r[2]).strip().lstrip("#").upper()[:6] or "6B7280",
             "type": str(r[3]).strip() or "Expense"} for r in _pad(data["cats"], 4) if str(r[0]).strip() and str(r[1]).strip()]
    type_of = {c["sub"]: c["type"] for c in cats}
    names = sorted({c["cat"] for c in cats})
    txs = []
    for i, r in enumerate(_pad(data["tx"], 7)):
        if not str(r[2]).strip() or not isinstance(r[5], (int, float)) or isinstance(r[5], bool):
            continue
        try:
            d = to_date(jalali_text(r[0]))
        except StoreError as e:
            report.skip(f"entry on sheet row {4 + i}", str(e))
            continue
        if float(r[5]) == 0:
            report.skip(f"entry on sheet row {4 + i}", "amount is zero")
            continue
        txs.append({"date": d, "cat": str(r[2]).strip(), "sub": str(r[3]).strip(), "desc": str(r[4]).strip(),
                    "amount": float(r[5]), "type": str(r[6]).strip() or type_of.get(str(r[3]).strip(), "Expense")})
    budgets = []
    for r in _pad(data["budget"], 3):
        if str(r[0]).strip().upper().startswith("TOTAL"):
            break
        if str(r[0]).strip():
            label = str(r[0]).strip()
            budgets.append({"cat": match_category(label, names) or label, "amount": num(r[2]), "note": ""})
    debts = []
    for r in _pad(data["debts"], 9):
        if str(r[0]).strip().upper() == "TOTAL":
            break
        if str(r[0]).strip():
            debts.append({"name": str(r[0]).strip(), "original": num(r[1]), "current": num(r[2]), "minpay": num(r[3]),
                          "rate": num(r[4]), "due": parse_due(r[8])})
    goals = []
    for i, r in enumerate(_pad(data["goals"], 4)):
        if str(r[0]).strip():
            goals.append({"name": str(r[0]).strip(), "target": num(r[1]), "current": num(r[2]), "date": jalali_text(r[3])})
    return {"cats": cats, "tx": txs, "budgets": budgets, "debts": debts, "goals": goals,
            "bills": parse_bills(data["dash"], report)}


# -- writing --------------------------------------------------------------------------------------------------------------
def write(db: Database, built, platform, external_id, name, kind, currency, opening, report):
    acc = Accounts(db)
    ident = acc.find_identity(platform, external_id)
    if ident is None:
        _, ident = acc.sign_up(platform, external_id, external_id, f"{platform} {external_id}")
    uid = ident["user_id"]
    if any(m["name"] == name for m in acc.memberships(uid)):
        raise SystemExit(f"{platform}:{external_id} already has a budget called '{name}'. Use --name to pick another "
                         "(this protects you from importing twice).")
    ws = acc.create_workspace(uid, name, kind, currency)
    st = WorkspaceStore(db, ws["id"])
    try:
        with db.session() as s:
            s.execute(delete(Category).where(Category.workspace_id == ws["id"]))
            s.execute(delete(Budget).where(Budget.workspace_id == ws["id"]))
            for i, c in enumerate(built["cats"]):
                s.add(Category(workspace_id=ws["id"], cat=c["cat"], sub=c["sub"], color=c["color"], ttype=c["type"], position=i))
            unpaid_min = sum(d["minpay"] for d in built["debts"] if d["current"] > 0)
            seen = set()
            for i, b in enumerate(built["budgets"]):
                if b["cat"] in seen:
                    report.skip(f"budget row '{b['cat']}'", "duplicate")
                    continue
                seen.add(b["cat"])
                auto = b["cat"] == "Debt" and unpaid_min and round(abs(b["amount"])) == round(unpaid_min)
                s.add(Budget(workspace_id=ws["id"], category=b["cat"], amount=b["amount"], position=i,
                             auto="debt_min" if auto else None,
                             note="Follows the minimum payments of your unpaid debts." if auto else ""))
            for t in built["tx"]:
                s.add(Transaction(workspace_id=ws["id"], date=t["date"], cat=t["cat"], sub=t["sub"], description=t["desc"][:500],
                                  amount=t["amount"], ttype=t["type"], created_by=uid, source="import"))
        for d in built["debts"]:
            st.add_debt(d["name"], d["original"], d["current"], d["minpay"], d["rate"], d["due"])
        for g in built["goals"]:
            try:
                st.add_goal(g["name"], g["target"], g["current"], g["date"])
            except StoreError as e:
                report.skip(f"goal '{g['name']}'", str(e))
        for b in built["bills"]:
            st.add_bill(b["name"], b["due"], b["amount"])
            if b["paid"]:
                st.mark_bill(st.bills()[-1]["row"], True)
        if opening is not None:
            st.set_opening(opening)
        if config.GEMINI_API_KEY:
            st.update_state(lambda s: s.__setitem__("ai_on", True))      # it was on before; the owner can switch it off
    except BaseException:
        acc.delete_workspace(ws["id"], uid)
        raise
    return ws


def run_import(args):
    if bool(args.xlsx) == bool(args.google):
        print("Give exactly one of --xlsx FILE or --google SHEET_ID.", file=sys.stderr)
        return 2
    try:
        platform, external = args.owner.split(":", 1)
        assert platform in ("telegram", "bale") and external.strip()
    except Exception:
        print("--owner must look like telegram:123456789 or bale:123456789", file=sys.stderr)
        return 2
    data = read_xlsx(args.xlsx) if args.xlsx else read_google(args.google, args.creds)
    opening = None
    if args.state:
        opening = json.loads(Path(args.state).read_text(encoding="utf-8")).get("opening")
    report = Report()
    built = build(data, report)
    report.counts = {"categories": len(built["cats"]), "entries": len(built["tx"]), "budgets": len(built["budgets"]),
                     "debts": len(built["debts"]), "goals": len(built["goals"]), "bills": len(built["bills"])}
    if opening is not None:
        report.counts["opening"] = f"{opening:,.0f}"
    if not built["cats"]:
        print("No categories found: this does not look like a DidbaanBot sheet.", file=sys.stderr)
        return 1
    print(("Dry run: would import\n" if args.dry_run else "Importing\n") + report.text())
    if args.dry_run:
        return 0
    db = Database()
    db.upgrade()
    ws = write(db, built, platform, external.strip(), args.name, args.kind, args.currency, opening, report)
    print(f"\nDone. Budget '{ws['name']}' (#{ws['id']}) belongs to {platform}:{external}.")
    if report.skipped:
        print(report.text())
    print("Next: start the bot. They open it and see this budget. Invite the second person from Budgets and sharing.")
    return 0

