"""All budget data of one workspace: the database version of what sheets.py did for the Google Sheet.

Rules this module follows:

* Every query carries the workspace id, so one workspace can never read or write another's rows.
* A multi-step change (an entry plus the debt or goal balance it moves) is ONE database transaction.
* The reading side returns the same plain dicts the old `Sheet` returned (`snapshot`, `categories`, `debts` ...), so
  reports, charts, forecasts and insights did not have to change. `row` is now the row's database id.
* Dates are stored as real dates (Gregorian) and handed out as Jalali 'yyyy-mm-dd' strings.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from didbaan import templates
from didbaan.db import Database
from didbaan.models import Bill, Budget, Category, Debt, Goal, Recurring, Transaction, User, Workspace
from didbaan.util import distinct_color, fmt, g2j, j2g, near_color, occurrence, parse_due

MAX_AMOUNT = 1e15
MAX_RECURRING = 60
TTYPES = ("Income", "Expense", "Debt", "Savings")


class StoreError(Exception):
    """Something the person can fix; the message is shown to them."""


LayoutError = StoreError            # the old name, still used by the bulk-update code


def same_item(items, ref):
    """The debt or goal a person picked, found by id and name; by name alone when the id is gone."""
    return (next((x for x in items if x["row"] == ref.get("row") and x["name"] == ref["name"]), None)
            or next((x for x in items if x["name"] == ref["name"]), None))


def match_category(name, cats):
    """A budget row's name -> the category it means ('Debt Payments' -> 'Debt'), or None when nothing fits."""
    by_low = {c.lower(): c for c in cats}
    low = re.sub(r"\s+", " ", str(name).strip().lower())
    if low in by_low:
        return by_low[low]
    base = re.sub(r"\s+", " ", re.sub(r"\b(payments?|budgets?|plans?)\b", "", low)).strip()
    return by_low.get(base) or by_low.get(base.rstrip("s"))


def to_date(text) -> date:
    """A Jalali 'yyyy-mm-dd' string as the date to store."""
    try:
        d = j2g(text)
    except (ValueError, TypeError, OverflowError):
        raise StoreError(f"'{text}' is not a date that exists.")
    if not 1900 <= d.year <= 2200:
        raise StoreError("That date is out of range.")
    return d


def money_value(x, what="amount"):
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise StoreError(f"The {what} is not a number.")
    if not math.isfinite(v) or abs(v) >= MAX_AMOUNT:
        raise StoreError(f"The {what} is out of range.")
    return round(v, 2)


def seed_workspace(s: Session, workspace_id: int, kind: str) -> None:
    """Give a new workspace its categories and one (empty) budget row per category."""
    pos = 0
    for cat, color, ttype, subs in templates.tree(kind):
        for sub in subs:
            s.add(Category(workspace_id=workspace_id, cat=cat, sub=sub, color=color, ttype=ttype, position=pos))
            pos += 1
    for i, (cat, ttype) in enumerate(templates.budget_rows(kind)):
        s.add(Budget(workspace_id=workspace_id, category=cat, amount=0.0, position=i,
                     auto="debt_min" if cat == "Debt" else None,
                     note="Follows the minimum payments of your unpaid debts. Type an amount to fix it."
                     if cat == "Debt" else ""))


class WorkspaceStore:
    def __init__(self, db: Database, workspace_id: int):
        self.db = db
        self.wid = workspace_id

    # -- the workspace itself ------------------------------------------------------------------------------------
    def info(self) -> dict:
        with self.db.session() as s:
            w = s.get(Workspace, self.wid)
            if w is None:
                raise StoreError("This workspace no longer exists.")
            return {"id": w.id, "name": w.name, "kind": w.kind, "currency": w.currency, "timezone": w.timezone,
                    "opening": w.opening}

    def set_opening(self, value) -> None:
        with self.db.session() as s:
            s.get(Workspace, self.wid).opening = None if value is None else money_value(value, "balance")

    def state(self) -> dict:
        with self.db.session() as s:
            return dict(s.get(Workspace, self.wid).state or {})

    def update_state(self, fn) -> dict:
        """fn(dict) mutates the workspace's small state dict (job markers, AI counters, last bulk update)."""
        with self.db.session() as s:
            w = s.get(Workspace, self.wid)
            st = dict(w.state or {})
            fn(st)
            w.state = st
            return st

    # -- categories ------------------------------------------------------------------------------------------------
    def _categories(self, s: Session):
        return list(s.scalars(select(Category).where(Category.workspace_id == self.wid)
                              .order_by(Category.position, Category.id)))

    def categories(self, force=False):
        with self.db.session() as s:
            return [{"row": c.id, "cat": c.cat, "sub": c.sub, "color": c.color, "type": c.ttype}
                    for c in self._categories(s)]

    def _renumber(self, rows):
        for i, r in enumerate(rows):
            if r.position != i:
                r.position = i

    def add_sub(self, cat, sub):
        """A new sub-category at the end of its category. Returns its colour."""
        with self.db.session() as s:
            rows = self._categories(s)
            group = [c for c in rows if c.cat == cat]
            if not group:
                raise StoreError(f"Category '{cat}' does not exist.")
            if any(c.cat == cat and c.sub.lower() == sub.lower() for c in rows):
                raise StoreError(f"'{sub}' already exists under {cat}.")
            color = near_color([c.color for c in group], [c.color for c in rows], f"{cat}:{sub}")
            new = Category(workspace_id=self.wid, cat=cat, sub=sub, color=color, ttype=group[0].ttype, position=0)
            s.add(new)
            rows.insert(rows.index(group[-1]) + 1, new)
            self._renumber(rows)
            return color

    def add_category(self, name, sub, budget, note=""):
        """A new expense category with its first sub-category and its budget row, placed just above 'Other'."""
        with self.db.session() as s:
            rows = self._categories(s)
            if any(c.cat.lower() == name.lower() for c in rows):
                raise StoreError(f"Category '{name}' already exists.")
            color = distinct_color([c.color for c in rows], name)
            at = next((i for i, c in enumerate(rows) if c.cat == "Other"), len(rows))
            new = Category(workspace_id=self.wid, cat=name, sub=sub, color=color, ttype="Expense", position=0)
            s.add(new)
            rows.insert(at, new)
            self._renumber(rows)
            buds = list(s.scalars(select(Budget).where(Budget.workspace_id == self.wid)
                                  .order_by(Budget.position, Budget.id)))
            nb = Budget(workspace_id=self.wid, category=name, amount=-abs(money_value(budget, "budget")),
                        note=note[:200], position=0)
            s.add(nb)
            buds.insert(next((i for i, b in enumerate(buds) if b.category == "Other"), len(buds)), nb)
            for i, b in enumerate(buds):
                b.position = i
            return color

    # -- entries ---------------------------------------------------------------------------------------------------
    def _type_lookup(self, s: Session):
        rows = self._categories(s)
        pair = {(c.cat, c.sub): c.ttype for c in rows}
        sub = {}
        for c in rows:
            sub.setdefault(c.sub, c.ttype)
        return pair, sub

    @staticmethod
    def _type_of(lookup, cat, sub, stored):
        pair, by_sub = lookup
        return pair.get((cat, sub)) or by_sub.get(sub) or stored

    def tx_rows(self, month=None):
        """Live entries, oldest first. `month` ('1405-07') limits them to one Jalali month."""
        with self.db.session() as s:
            return self._tx_rows(s)

    def _tx_rows(self, s: Session, start=None):
        lookup = self._type_lookup(s)
        names = {u.id: u.name for u in s.scalars(select(User).where(
            User.id.in_(select(Transaction.created_by).where(Transaction.workspace_id == self.wid).distinct())))}
        q = select(Transaction).where(Transaction.workspace_id == self.wid, Transaction.deleted_at.is_(None))
        if start is not None:
            q = q.where(Transaction.date >= start)
        q = q.order_by(Transaction.date, Transaction.id)
        return [{"row": t.id, "date": g2j(t.date), "cat": t.cat, "sub": t.sub, "desc": t.description or "",
                 "amount": float(t.amount), "type": self._type_of(lookup, t.cat, t.sub, t.ttype),
                 "by": names.get(t.created_by, "")} for t in s.scalars(q)]

    def add_entry(self, date_j, cat, sub, desc, amount, by=None, source="bot", debt=None, goal=None):
        """Saves one entry. `debt` / `goal` = (reference dict, positive amount paid or saved): that balance moves in the
        same transaction. Returns {'id', 'side', 'extra': [text parts]} ('extra' is for the receipt)."""
        d = to_date(date_j)
        amount = money_value(amount)
        if amount == 0:
            raise StoreError("The amount cannot be zero.")
        with self.db.session() as s:
            lookup = self._type_lookup(s)
            ttype = self._type_of(lookup, cat, sub, "Expense")
            side, extra = None, []
            if debt:
                ref, pay = debt
                row = self._pick(s, Debt, ref)
                if row is not None:
                    old = float(row.current)
                    row.current = round(max(0.0, old - float(pay)), 2)
                    side = {"kind": "debt", "name": row.name, "row": row.id, "old": old}
                    extra.append({"kind": "debt", "name": row.name, "old": old, "new": float(row.current)})
            elif goal:
                ref, add = goal
                row = self._pick(s, Goal, ref)
                if row is not None:
                    old = float(row.current)
                    row.current = round(old + float(add), 2)
                    side = {"kind": "goal", "name": row.name, "row": row.id, "old": old}
                    extra.append({"kind": "goal", "name": row.name, "old": old, "new": float(row.current),
                                  "target": float(row.target)})
            tx = Transaction(workspace_id=self.wid, date=d, cat=cat, sub=sub, description=(desc or "")[:500],
                             amount=amount, ttype=ttype, created_by=by, source=source, side=side)
            s.add(tx)
            s.flush()
            return {"id": tx.id, "side": side, "extra": extra, "type": ttype}

    def _pick(self, s: Session, model, ref):
        rows = list(s.scalars(select(model).where(model.workspace_id == self.wid).with_for_update()))
        return (next((r for r in rows if r.id == ref.get("row") and r.name == ref["name"]), None)
                or next((r for r in rows if r.name == ref["name"]), None))

    def _live_tx(self, s: Session, tx_id) -> Transaction:
        t = s.get(Transaction, tx_id)
        if t is None or t.workspace_id != self.wid or t.deleted_at is not None:
            raise StoreError("I could not find that entry any more. It may have been removed already.")
        return t

    def delete_entry(self, tx_id):
        """History's Delete: the entry goes away, balances stay as they are."""
        with self.db.session() as s:
            self._live_tx(s, tx_id).deleted_at = datetime.now(timezone.utc)

    def last_undoable(self, user_id):
        """The newest entry this person added through the bot (or a bank message), if it is still there."""
        with self.db.session() as s:
            t = s.scalars(select(Transaction).where(
                Transaction.workspace_id == self.wid, Transaction.deleted_at.is_(None),
                Transaction.created_by == user_id, Transaction.source.in_(("bot", "sms")))
                .order_by(Transaction.created_at.desc(), Transaction.id.desc()).limit(1)).first()
            if t is None:
                return None
            return {"row": t.id, "date": g2j(t.date), "cat": t.cat, "sub": t.sub, "desc": t.description or "",
                    "amount": float(t.amount)}

    def undo_entry(self, tx_id):
        """Takes an entry back and puts the debt or goal balance it moved back as it was."""
        with self.db.session() as s:
            t = self._live_tx(s, tx_id)
            t.deleted_at = datetime.now(timezone.utc)
            side = t.side
            if side:
                model = Debt if side["kind"] == "debt" else Goal
                row = self._pick(s, model, side)
                if row is not None:
                    row.current = side["old"]

    def debts_paid_in(self, month):
        """Names of the debts that got a payment in a Jalali month ('1405-07'), for the reminders."""
        with self.db.session() as s:
            txs = self._tx_rows(s)
            ids = [t["row"] for t in txs if t["date"].startswith(month) and t["type"] == "Debt"]
            if not ids:
                return set()
            rows = s.scalars(select(Transaction).where(Transaction.id.in_(ids)))
            return {t.side["name"] for t in rows if t.side and t.side.get("kind") == "debt"}

    # -- debts -------------------------------------------------------------------------------------------------------
    def debts(self):
        with self.db.session() as s:
            return self._debts(s)

    def _debts(self, s):
        rows = s.scalars(select(Debt).where(Debt.workspace_id == self.wid).order_by(Debt.position, Debt.id))
        return [{"row": d.id, "name": d.name, "original": float(d.original), "current": float(d.current),
                 "minpay": float(d.minpay), "rate": float(d.rate), "due": parse_due(d.due_day)} for d in rows]

    def add_debt(self, name, original, current, minpay, rate, due):
        with self.db.session() as s:
            n = len(self._debts(s))
            s.add(Debt(workspace_id=self.wid, name=name, original=money_value(original, "balance"),
                       current=money_value(current, "balance"), minpay=money_value(minpay, "payment"),
                       rate=float(rate or 0), due_day=due, position=n))

    # -- goals -------------------------------------------------------------------------------------------------------
    def goals(self):
        with self.db.session() as s:
            return self._goals(s)

    def _goals(self, s):
        rows = s.scalars(select(Goal).where(Goal.workspace_id == self.wid).order_by(Goal.position, Goal.id))
        return [{"row": g.id, "name": g.name, "target": float(g.target), "current": float(g.current),
                 "date": g2j(g.target_date) if g.target_date else ""} for g in rows]

    def add_goal(self, name, target, current, date_j):
        with self.db.session() as s:
            n = len(self._goals(s))
            s.add(Goal(workspace_id=self.wid, name=name, target=money_value(target, "target"),
                       current=money_value(current, "amount"), target_date=to_date(date_j) if date_j else None,
                       position=n))

    # -- bills -------------------------------------------------------------------------------------------------------
    def bills(self):
        with self.db.session() as s:
            return self._bills(s)

    def _bills(self, s):
        rows = s.scalars(select(Bill).where(Bill.workspace_id == self.wid).order_by(Bill.position, Bill.id))
        return [{"row": b.id, "name": b.name, "due": parse_due(b.due_day), "amount": float(b.amount),
                 "paid": bool(b.paid)} for b in rows]

    def add_bill(self, name, due, amount):
        with self.db.session() as s:
            n = len(self._bills(s))
            s.add(Bill(workspace_id=self.wid, name=name, due_day=due, amount=money_value(amount, "amount"),
                       paid=False, position=n))

    def mark_bill(self, bill_id, paid=True):
        with self.db.session() as s:
            b = s.get(Bill, bill_id)
            if b is None or b.workspace_id != self.wid:
                raise StoreError("That bill no longer exists.")
            b.paid = bool(paid)

    def reset_bills(self):
        with self.db.session() as s:
            for b in s.scalars(select(Bill).where(Bill.workspace_id == self.wid, Bill.paid.is_(True))):
                b.paid = False

    # -- budgets -----------------------------------------------------------------------------------------------------
    def budgets(self):
        """Budget rows. Expense budgets are negative and Income positive. The Debt row can follow the debts."""
        with self.db.session() as s:
            return self._budgets(s)

    def _budgets(self, s):
        rows = list(s.scalars(select(Budget).where(Budget.workspace_id == self.wid).order_by(Budget.position, Budget.id)))
        mins = -sum(d["minpay"] for d in self._debts(s) if d["current"] > 0)
        return [{"row": b.id, "cat": b.category, "label": b.category,
                 "amount": mins if b.auto == "debt_min" else float(b.amount), "note": b.note or "",
                 "auto": b.auto} for b in rows]

    def budget_is_auto(self, budget_id):
        with self.db.session() as s:
            b = s.get(Budget, budget_id)
            return bool(b and b.workspace_id == self.wid and b.auto)

    def set_budget(self, budget_id, cat, amount):
        """Expense budgets are stored negative and Income positive. A typed amount makes an automatic budget fixed."""
        with self.db.session() as s:
            b = s.get(Budget, budget_id)
            if b is None or b.workspace_id != self.wid:
                raise StoreError("That budget row no longer exists.")
            v = abs(money_value(amount, "budget"))
            b.amount = v if cat == "Income" else -v
            b.auto = None

    # -- recurring entries ---------------------------------------------------------------------------------------------
    @staticmethod
    def _recurring_dict(r: Recurring):
        return {"row": r.id, "type": r.ttype, "cat": r.cat, "sub": r.sub, "desc": r.description or "",
                "amount": float(r.amount), "day": r.day, "mode": r.mode, "active": bool(r.active),
                "last": r.last_month or "", "by": r.created_by}

    def recurring(self):
        with self.db.session() as s:
            rows = s.scalars(select(Recurring).where(Recurring.workspace_id == self.wid).order_by(Recurring.day, Recurring.id))
            return [self._recurring_dict(r) for r in rows]

    def add_recurring(self, ttype, cat, sub, desc, amount, day, mode, by=None, today=None):
        """Starts a monthly entry. When its day has already passed this month, the first posting is next month."""
        if ttype not in ("Expense", "Income"):
            raise StoreError("A recurring entry is an expense or an income.")
        if mode not in ("auto", "ask"):
            raise StoreError("Unknown mode.")
        if not isinstance(day, int) or not 1 <= day <= 31:
            raise StoreError("The day must be between 1 and 31.")
        amount = abs(money_value(amount))
        if amount == 0:
            raise StoreError("The amount cannot be zero.")
        with self.db.session() as s:
            if s.scalar(select(func.count()).select_from(Recurring).where(Recurring.workspace_id == self.wid)) >= MAX_RECURRING:
                raise StoreError(f"A budget can hold {MAX_RECURRING} recurring entries.")
            if not any(c.cat == cat and c.sub == sub for c in self._categories(s)):
                raise StoreError("That category no longer exists.")
            last = None
            if today is not None and occurrence(today.year, today.month, day) < today:
                last = f"{today.year:04d}-{today.month:02d}"
            r = Recurring(workspace_id=self.wid, ttype=ttype, cat=cat, sub=sub, description=(desc or "")[:500],
                          amount=amount, day=day, mode=mode, active=True, last_month=last, created_by=by)
            s.add(r)
            s.flush()
            return self._recurring_dict(r)

    def _recurring_row(self, s, rid) -> Recurring:
        r = s.get(Recurring, rid)
        if r is None or r.workspace_id != self.wid:
            raise StoreError("That recurring entry no longer exists.")
        return r

    def update_recurring(self, rid, active=None, mode=None):
        with self.db.session() as s:
            r = self._recurring_row(s, rid)
            if active is not None:
                r.active = bool(active)
            if mode is not None:
                if mode not in ("auto", "ask"):
                    raise StoreError("Unknown mode.")
                r.mode = mode
            return self._recurring_dict(r)

    def delete_recurring(self, rid):
        with self.db.session() as s:
            s.delete(self._recurring_row(s, rid))

    def due_recurring(self, today):
        """Active recurring entries whose day has come this (Jalali) month and that were not handled yet."""
        month = f"{today.year:04d}-{today.month:02d}"
        return [r for r in self.recurring()
                if r["active"] and r["last"] != month and occurrence(today.year, today.month, r["day"]) <= today]

    def settle_recurring(self, rid, month, post, by=None, auto=False):
        """Posts (or just skips) one recurring entry for `month`, exactly once: a second call for the same month
        returns None. Returns the saved entry's id and amount when it posted."""
        with self.db.session() as s:
            r = s.scalars(select(Recurring).where(Recurring.id == rid, Recurring.workspace_id == self.wid)
                          .with_for_update()).first()
            if r is None or r.last_month == month:
                return None
            r.last_month = month
            if not post:
                return {"id": None, "skipped": True}
            y, m = int(month[:4]), int(month[5:7])
            d = to_date(fmt(occurrence(y, m, r.day)))
            amount = float(r.amount) if r.ttype == "Income" else -float(r.amount)
            tx = Transaction(workspace_id=self.wid, date=d, cat=r.cat, sub=r.sub, description=r.description or "",
                             amount=amount, ttype=r.ttype, created_by=by if by is not None else r.created_by,
                             source="recur")                  # the column holds 8 characters
            s.add(tx)
            s.flush()
            return {"id": tx.id, "amount": amount, "cat": r.cat, "sub": r.sub, "desc": r.description or "",
                    "date": fmt(occurrence(y, m, r.day)), "auto": auto, "skipped": False}

    # -- everything the reports need ---------------------------------------------------------------------------------
    def snapshot(self, light=False, since=None):
        """Everything the reports need. `light` skips debts, goals and bills. One consistent read.
        `since` ('1405-09') reads only the entries from that Jalali month on and adds `carry`, the total of everything
        before it, so the balance still comes out right: enough for one month's numbers, much faster for a big budget."""
        with self.db.session() as s:
            w = s.get(Workspace, self.wid)
            start = to_date(f"{since}-01") if since else None
            snap = {"cats": [{"row": c.id, "cat": c.cat, "sub": c.sub, "color": c.color, "type": c.ttype}
                             for c in self._categories(s)],
                    "txs": self._tx_rows(s, start), "budgets": self._budgets(s), "debts": [], "goals": [], "bills": [],
                    "opening": w.opening if w else None}
            if start is not None:
                snap["carry"] = float(s.scalar(select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                    Transaction.workspace_id == self.wid, Transaction.deleted_at.is_(None), Transaction.date < start)))
            if not light:
                snap.update(debts=self._debts(s), goals=self._goals(s), bills=self._bills(s))
            return snap

    def integrity(self):
        """Things that look wrong in the data (nothing here is changed)."""
        snap = self.snapshot()
        issues = []
        pairs = {(c["cat"], c["sub"]) for c in snap["cats"]}
        names = {c["cat"] for c in snap["cats"]}
        orphan = {(t["cat"], t["sub"]) for t in snap["txs"] if (t["cat"], t["sub"]) not in pairs}
        for cat, sub in sorted(orphan)[:10]:
            n = sum(1 for t in snap["txs"] if (t["cat"], t["sub"]) == (cat, sub))
            issues.append(f"{n} entries use '{cat} / {sub}', which is not in your category list.")
        for b in snap["budgets"]:
            if b["cat"] not in names:
                issues.append(f"The budget row '{b['cat']}' has no category.")
        for d in snap["debts"]:
            if d["current"] > d["original"] > 0:
                issues.append(f"Debt '{d['name']}' is above its original balance.")
        return issues

    def export_all(self):
        """Everything in the workspace as plain data (for /export)."""
        snap = self.snapshot()
        return {"workspace": self.info(), "categories": snap["cats"], "budgets": snap["budgets"],
                "debts": snap["debts"], "goals": snap["goals"], "bills": snap["bills"], "entries": snap["txs"]}

    # -- bulk update support (see bulk.py) ---------------------------------------------------------------------------
    def table(self, key):
        """(headers, computed headers, rows) of one bulk-update section. A row is {'row': id, 'vals': {header: value}}."""
        spec = TABLES[key]
        with self.db.session() as s:
            rows = spec["read"](self, s)
        return list(spec["headers"]), set(spec["computed"]), rows

    def write_cells(self, key, cells, check=None):
        """Writes cells [{'row', 'header', 'new'}] of one section in ONE transaction. `check(vals_now, cell)` may veto a
        cell (it must return True when the cell still holds what the preview saw); a veto writes nothing."""
        spec = TABLES[key]
        with self.db.session() as s:
            if check is not None:
                now = {r["row"]: r["vals"] for r in spec["read"](self, s)}
                for c in cells:
                    if c["row"] not in now or not check(now[c["row"]], c):
                        raise StoreError(f"Row {c['row']} ({c['header']}) was changed after the preview.")
            spec["write"](self, s, cells)


# ---------------------------------------------------------------------------------------------------------------------
# Bulk-update sections: how each one is shown as a table and how a changed cell is written back.
# ---------------------------------------------------------------------------------------------------------------------
def _status(pct):
    return "Paid Off" if pct >= 1 else "Halfway There" if pct >= 0.5 else "Making Progress" if pct >= 0.25 else "Just Started"


def _read_transactions(st, s):
    return [{"row": t["row"], "vals": {"Date": t["date"], "Month": t["date"][:7], "Category": t["cat"],
                                       "Sub-category": t["sub"], "Description": t["desc"], "Amount": t["amount"],
                                       "Type": t["type"]}} for t in st._tx_rows(s)]


def _read_categories(st, s):
    return [{"row": c.id, "vals": {"Category": c.cat, "Sub-category": c.sub, "Color (hex)": c.color, "Type": c.ttype}}
            for c in st._categories(s)]


def _read_budget(st, s):
    types = {c.cat: c.ttype for c in st._categories(s)}
    return [{"row": b["row"], "vals": {"Category": b["cat"], "Type": types.get(b["cat"], ""),
                                       "Monthly Budget": b["amount"], "Notes": b["note"]}} for b in st._budgets(s)]


def _read_debts(st, s):
    out = []
    for d in st._debts(s):
        paid = d["original"] - d["current"]
        pct = paid / d["original"] if d["original"] else 0.0
        out.append({"row": d["row"], "vals": {"Debt Name": d["name"], "Original Balance": d["original"],
                                              "Current Balance": d["current"], "Min. Payment": d["minpay"],
                                              "Interest Rate": d["rate"], "Total Paid": paid, "% Paid Off": pct,
                                              "Status": _status(pct), "Due Day": d["due"] or ""}})
    return out


def _read_goals(st, s):
    out = []
    for g in st._goals(s):
        pct = g["current"] / g["target"] if g["target"] else 0.0
        out.append({"row": g["row"], "vals": {"Goal Name": g["name"], "Target Amount": g["target"],
                                              "Current Amount": g["current"], "Target Date": g["date"],
                                              "% Complete": pct, "Days Remaining": "", "Status": _status(pct)}})
    return out


def _read_bills(st, s):
    return [{"row": b["row"], "vals": {"Bill": b["name"], "Due Day": b["due"] or "", "Amount": b["amount"],
                                       "Paid?": "Yes" if b["paid"] else "No"}} for b in st._bills(s)]


def _blank(v):
    return v is None or str(v).strip() == ""


def _write(model, fields):
    """fields: header -> (attribute, converter). Writes each cell onto its row."""
    def go(st, s, cells):
        for c in cells:
            obj = s.get(model, c["row"])
            if obj is None or obj.workspace_id != st.wid:
                raise StoreError(f"Row {c['row']} no longer exists.")
            attr, conv = fields[c["header"]]
            setattr(obj, attr, conv(c["new"]))
    return go


def _text(n):
    return lambda v: "" if _blank(v) else str(v)[:n]


def _num(v):
    return 0.0 if _blank(v) else money_value(v)


def _day(v):
    return None if _blank(v) else parse_due(v)


def _date_or_none(v):
    return None if _blank(v) else to_date(v)


def _write_transactions(st, s, cells):
    lookup = st._type_lookup(s)
    touched = set()
    for c in cells:
        t = s.get(Transaction, c["row"])
        if t is None or t.workspace_id != st.wid or t.deleted_at is not None:
            raise StoreError(f"Row {c['row']} no longer exists.")
        h, v = c["header"], c["new"]
        if h == "Date":
            t.date = to_date(v)
        elif h == "Category":
            t.cat = str(v)[:80]
        elif h == "Sub-category":
            t.sub = str(v)[:80]
        elif h == "Description":
            t.description = _text(500)(v)
        elif h == "Amount":
            t.amount = money_value(v)
        touched.add(t.id)
    for tid in touched:
        t = s.get(Transaction, tid)
        t.ttype = st._type_of(lookup, t.cat, t.sub, t.ttype)


def _write_categories(st, s, cells):
    for c in cells:
        obj = s.get(Category, c["row"])
        if obj is None or obj.workspace_id != st.wid:
            raise StoreError(f"Row {c['row']} no longer exists.")
        h, v = c["header"], c["new"]
        if h == "Category":
            obj.cat = str(v)[:80]
        elif h == "Sub-category":
            obj.sub = str(v)[:80]
        elif h == "Color (hex)":
            obj.color = str(v).lstrip("#").upper()[:6]
        elif h == "Type":
            obj.ttype = str(v)


def _write_budget(st, s, cells):
    cats = {c.cat: c.ttype for c in st._categories(s)}
    for c in cells:
        b = s.get(Budget, c["row"])
        if b is None or b.workspace_id != st.wid:
            raise StoreError(f"Row {c['row']} no longer exists.")
        if c["header"] == "Monthly Budget":
            v = money_value(c["new"], "budget")
            b.amount = abs(v) if b.category == "Income" or cats.get(b.category) == "Income" else -abs(v)
            b.auto = None
        elif c["header"] == "Notes":
            b.note = _text(200)(c["new"])
        elif c["header"] == "Category":
            b.category = str(c["new"])[:80]


def _write_bills(st, s, cells):
    for c in cells:
        b = s.get(Bill, c["row"])
        if b is None or b.workspace_id != st.wid:
            raise StoreError(f"Row {c['row']} no longer exists.")
        h, v = c["header"], c["new"]
        if h == "Bill":
            b.name = _text(60)(v)
        elif h == "Due Day":
            b.due_day = _day(v)
        elif h == "Amount":
            b.amount = _num(v)
        elif h == "Paid?":
            b.paid = str(v).strip().lower() == "yes"


TABLES = {
    "transactions": {"headers": ["Date", "Month", "Category", "Sub-category", "Description", "Amount", "Type"],
                     "computed": {"Month", "Type"}, "read": _read_transactions, "write": _write_transactions},
    "categories": {"headers": ["Category", "Sub-category", "Color (hex)", "Type"], "computed": set(),
                   "read": _read_categories, "write": _write_categories},
    "budget": {"headers": ["Category", "Type", "Monthly Budget", "Notes"], "computed": {"Type"},
               "read": _read_budget, "write": _write_budget},
    "debts": {"headers": ["Debt Name", "Original Balance", "Current Balance", "Min. Payment", "Interest Rate",
                          "Total Paid", "% Paid Off", "Status", "Due Day"],
              "computed": {"Total Paid", "% Paid Off", "Status"}, "read": _read_debts,
              "write": _write(Debt, {"Debt Name": ("name", _text(60)), "Original Balance": ("original", _num),
                                     "Current Balance": ("current", _num), "Min. Payment": ("minpay", _num),
                                     "Interest Rate": ("rate", lambda v: 0.0 if _blank(v) else float(v)),
                                     "Due Day": ("due_day", _day)})},
    "goals": {"headers": ["Goal Name", "Target Amount", "Current Amount", "Target Date", "% Complete",
                          "Days Remaining", "Status"], "computed": {"% Complete", "Days Remaining", "Status"},
              "read": _read_goals,
              "write": _write(Goal, {"Goal Name": ("name", _text(60)), "Target Amount": ("target", _num),
                                     "Current Amount": ("current", _num),
                                     "Target Date": ("target_date", _date_or_none)})},
    "bills": {"headers": ["Bill", "Due Day", "Amount", "Paid?"], "computed": set(), "read": _read_bills,
              "write": _write_bills},
}


def month_of(d) -> str:
    return fmt(d)[:7]
