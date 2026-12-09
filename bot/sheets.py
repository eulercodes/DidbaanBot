"""Everything that touches the Google Sheet.

Rules this module follows so the sheet's formulas, named ranges, charts and styling never break:

* Rows are added with the Sheets API *inside* existing ranges (insertDimension / insertRange), so
  every formula, named range, chart and conditional format that covers them grows automatically.
  After structural changes `check_integrity` verifies this and repairs anything that did not grow.
* New rows copy their formatting, merges, dropdowns and formulas from a neighbouring row.
* A structural change is sent as ONE batchUpdate, which Google applies all-or-nothing.
* Header labels are checked before every write; if somebody moved things around, the bot refuses
  to write instead of corrupting data (`LayoutError`).
"""
import re
import time

import gspread
from gspread.utils import rowcol_to_a1

import config
from util import S, distinct_color, fmt, hex_to_rgb, near_color, num, pad, parse_due, shift_formula, today_j

TX_NAMES = ["TxDate", "TxMonth", "TxCat", "TxSub", "TxAmt", "TxType"]
TX_FIRST = 4

EXPECTED = {
    "Transactions": ("A3:G3", ["Date", "Month", "Category", "Sub-category", "Description", "Amount", "Type"]),
    "Categories": ("A3:D3", ["Category", "Sub-category", "Color (hex)", "Type"]),
    "Budget Setup": ("A4:C4", ["Category", "Type", "Monthly Budget"]),
    "Debt Tracker": ("A3:E3", ["Debt Name", "Original Balance", "Current Balance", "Min. Payment", "Interest Rate"]),
    "Goals": ("A3:D3", ["Goal Name", "Target Amount", "Current Amount", "Target Date"]),
}


def same_item(items, ref):
    """The debt or goal a person picked, found by row and name; by name alone when rows moved. Two debts can share a name."""
    return (next((x for x in items if x["row"] == ref.get("row") and x["name"] == ref["name"]), None)
            or next((x for x in items if x["name"] == ref["name"]), None))


def match_category(name, cats):
    """Budget Setup row name -> the category it means ('Debt Payments' -> 'Debt'), or None when nothing fits.
    A budget row that does not carry its category's exact name never sees that category's spending."""
    by_low = {c.lower(): c for c in cats}
    low = re.sub(r"\s+", " ", str(name).strip().lower())
    if low in by_low:
        return by_low[low]
    base = re.sub(r"\s+", " ", re.sub(r"\b(payments?|budgets?|plans?)\b", "", low)).strip()
    return by_low.get(base) or by_low.get(base.rstrip("s"))


class LayoutError(Exception):
    """The sheet no longer looks the way the bot expects."""


# ----------------------------------------------------------------------------
# Request builders (1-based rows and columns, inclusive)
# ----------------------------------------------------------------------------
def G(sid, r1, c1, r2=None, c2=None):
    r2 = r2 or r1
    c2 = c2 or c1
    return {"sheetId": sid, "startRowIndex": r1 - 1, "endRowIndex": r2,
            "startColumnIndex": c1 - 1, "endColumnIndex": c2}


def rq_insert_rows(sid, row, n=1):
    return {"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                          "startIndex": row - 1, "endIndex": row - 1 + n},
                                "inheritFromBefore": row > 1}}


def rq_insert_cells(sid, r1, c1, r2, c2):
    return {"insertRange": {"range": G(sid, r1, c1, r2, c2), "shiftDimension": "ROWS"}}


def rq_copy(sid, src, dst, kind="PASTE_NORMAL"):
    return {"copyPaste": {"source": G(sid, *src), "destination": G(sid, *dst),
                          "pasteType": kind, "pasteOrientation": "NORMAL"}}


def cell_value(v):
    if v is None or v == "":
        return {}
    if isinstance(v, bool):
        return {"userEnteredValue": {"boolValue": v}}
    if isinstance(v, (int, float)):
        return {"userEnteredValue": {"numberValue": v}}
    if isinstance(v, S):
        return {"userEnteredValue": {"stringValue": str(v)}}
    s = str(v)
    if s.startswith("="):
        return {"userEnteredValue": {"formulaValue": s}}
    return {"userEnteredValue": {"stringValue": s}}


def rq_values(sid, row, col, values):
    return {"updateCells": {"rows": [{"values": [cell_value(v) for v in values]}],
                            "start": {"sheetId": sid, "rowIndex": row - 1, "columnIndex": col - 1},
                            "fields": "userEnteredValue"}}


def rq_color_cell(sid, row, col, text, hexcolor):
    r, g, b = [v / 255 for v in hex_to_rgb(hexcolor)]
    return {"updateCells": {
        "rows": [{"values": [{"userEnteredValue": {"stringValue": text},
                              "userEnteredFormat": {"backgroundColor": {"red": r, "green": g, "blue": b}}}]}],
        "start": {"sheetId": sid, "rowIndex": row - 1, "columnIndex": col - 1},
        "fields": "userEnteredValue,userEnteredFormat.backgroundColor"}}


def _walk_sources(obj, fn):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "sources" and isinstance(v, list):
                for s in v:
                    fn(s)
            else:
                _walk_sources(v, fn)
    elif isinstance(obj, list):
        for x in obj:
            _walk_sources(x, fn)


class Sheet:
    def __init__(self, gc=None):
        gc = gc or gspread.service_account(filename=config.CREDS)
        self.sh = gc.open_by_key(config.SHEET_ID)
        self._ws = {}
        self._cats = (0.0, [])
        self._meta = (0.0, None)
        self._guard_ok = 0.0

    # -- plumbing ---------------------------------------------------------------
    def ws(self, name):
        if name not in self._ws:
            self._ws[name] = self.sh.worksheet(name)
        return self._ws[name]

    def drop_cache(self):
        self._ws.clear()
        self._cats = (0.0, [])
        self._meta = (0.0, None)

    def get(self, name, rng, formulas=False):
        render = "FORMULA" if formulas else "UNFORMATTED_VALUE"
        return self.ws(name).get(rng, value_render_option=render)

    def put(self, name, cells, user_entered=False):
        data = [{"range": a1, "values": [[v]]} for a1, v in cells.items()]
        if data:
            self.ws(name).batch_update(
                data, value_input_option="USER_ENTERED" if user_entered else "RAW")

    def batch(self, reqs):
        if reqs:
            self.sh.batch_update({"requests": reqs})
            self.drop_cache()

    def get_num(self, name, cell):
        v = self.get(name, cell)
        return num(v[0][0]) if v and v[0] else 0.0

    def meta(self, force=False):
        if force or time.time() - self._meta[0] > 30 or self._meta[1] is None:
            data = self.sh.fetch_sheet_metadata(params={
                "fields": "namedRanges,sheets(properties(sheetId,title,gridProperties),charts)"})
            self._meta = (time.time(), data)
        return self._meta[1]

    def named(self, force=False):
        return {n["name"]: n for n in self.meta(force).get("namedRanges", [])}

    def sheet_title(self, sheet_id):
        for s in self.meta().get("sheets", []):
            if s["properties"]["sheetId"] == sheet_id:
                return s["properties"]["title"]
        return None

    def guard(self):
        """Refuse to write when the header labels are not where the bot expects them."""
        if time.time() - self._guard_ok < 60:
            return
        ranges = [f"'{n}'!{r}" for n, (r, _) in EXPECTED.items()]
        res = self.sh.values_batch_get(ranges, params={"valueRenderOption": "UNFORMATTED_VALUE"})
        bad = []
        for (name, (rng, want)), vr in zip(EXPECTED.items(), res.get("valueRanges", [])):
            first = (vr.get("values") or [[]])[0]
            got = [str(x).strip().lower() for x in first][:len(want)]
            if got != [w.lower() for w in want]:
                bad.append(f"{name} {rng} should read {want}")
        if bad:
            raise LayoutError("The sheet layout changed, so I will not write to it. "
                              + "; ".join(bad))
        self._guard_ok = time.time()

    # -- categories --------------------------------------------------------------
    def categories(self, force=False):
        if force or time.time() - self._cats[0] > 60:
            rows = pad(self.get("Categories", "A4:D"), 4)
            cats = [{"row": 4 + i, "cat": str(r[0]), "sub": str(r[1]),
                     "color": str(r[2]).strip().lstrip("#"), "type": str(r[3])}
                    for i, r in enumerate(rows) if r[0] and r[1]]
            self._cats = (time.time(), cats)
        return self._cats[1]

    def add_sub(self, cat, sub):
        """New sub-category, inserted inside the Categories block so every range grows with it."""
        self.guard()
        cats = self.categories(force=True)
        group = [c for c in cats if c["cat"] == cat]
        if not group:
            raise ValueError(f"Category '{cat}' does not exist.")
        if any(c["cat"] == cat and c["sub"].lower() == sub.lower() for c in cats):
            raise ValueError(f"'{sub}' already exists under {cat}.")
        sid = self.ws("Categories").id
        last = max(c["row"] for c in group)
        end = max(c["row"] for c in cats)
        at = last + 1 if last < end else last        # always inside the existing block
        tmpl = last if at == last + 1 else last + 1  # row to copy styling from, after the insert
        color = near_color([c["color"] for c in group], [c["color"] for c in cats], f"{cat}:{sub}")
        reqs = [rq_insert_cells(sid, at, 1, at, 4),
                rq_copy(sid, (tmpl, 1, tmpl, 4), (at, 1, at, 4)),
                rq_values(sid, at, 1, [S(cat), S(sub)]),
                rq_color_cell(sid, at, 3, color, color),
                rq_values(sid, at, 4, [group[0]["type"]])]
        self.batch(reqs)
        self.check_integrity(repair=True)
        return color

    def add_category(self, name, sub, budget, note=""):
        """New expense category with its first sub-category, budget row, chart row and dashboard row.

        Everything is inserted just above 'Other' (the last item of every list) in one atomic
        request, so all named ranges, charts and formulas that cover those lists grow with it."""
        self.guard()
        cats = self.categories(force=True)
        if any(c["cat"].lower() == name.lower() for c in cats):
            raise ValueError(f"Category '{name}' already exists.")
        ids = {n: self.ws(n).id for n in ("Categories", "Budget Setup", "_Calc", "Dashboard")}

        cat_rows = pad(self.get("Categories", "A4:D"), 4)
        o_cat = next((4 + i for i, r in enumerate(cat_rows) if str(r[0]) == "Other"), None)
        top = pad(self.get("Categories", "F4:F"), 1)
        o_top = next((4 + i for i, r in enumerate(top) if str(r[0]) == "Other"), None)
        bud = pad(self.get("Budget Setup", "A5:A"), 1)
        o_bud = next((5 + i for i, r in enumerate(bud) if str(r[0]) == "Other"), None)
        calc = [str(r[0]) for r in pad(self.get("_Calc", "G2:G"), 1)]
        o_calc = next((2 + i for i, v in enumerate(calc) if v == "Other"), None)
        dash = [str(r[0]) for r in pad(self.get("Dashboard", "B60:B140"), 1)]
        labels = calc[:calc.index("Other") + 1] if "Other" in calc else []
        d_first = next((60 + i for i, v in enumerate(dash) if labels and v == labels[0]), None)
        if None in (o_cat, o_top, o_bud, o_calc, d_first) or o_cat < 5 or o_bud < 6 or o_calc < 3:
            raise LayoutError("Could not find the 'Other' row in Categories, Budget Setup, _Calc "
                              "and the Dashboard category table, so I cannot add a category safely.")
        if dash[d_first - 60:d_first - 60 + len(labels)] != labels:
            raise LayoutError("The Dashboard category table no longer matches the _Calc list, so I "
                              "cannot add a category safely. Please add it by hand.")
        o_dash = d_first + len(labels) - 1

        color = distinct_color([c["color"] for c in cats], name)
        c, b, k, d = ids["Categories"], ids["Budget Setup"], ids["_Calc"], ids["Dashboard"]
        reqs = [
            # Categories A:D block
            rq_insert_cells(c, o_cat, 1, o_cat, 4),
            rq_copy(c, (o_cat - 1, 1, o_cat - 1, 4), (o_cat, 1, o_cat, 4)),
            rq_values(c, o_cat, 1, [S(name), S(sub)]),
            rq_color_cell(c, o_cat, 3, color, color),
            rq_values(c, o_cat, 4, ["Expense"]),
            # Categories F "Top Categories" list
            rq_insert_cells(c, o_top, 6, o_top, 6),
            rq_copy(c, (o_top - 1, 6, o_top - 1, 6), (o_top, 6, o_top, 6)),
            rq_values(c, o_top, 6, [S(name)]),
            # Budget Setup row (expense budgets are stored negative)
            rq_insert_rows(b, o_bud),
            rq_copy(b, (o_bud - 1, 1, o_bud - 1, 4), (o_bud, 1, o_bud, 4)),
            rq_values(b, o_bud, 1, [S(name)]),
            rq_values(b, o_bud, 3, [-abs(budget)]),
            rq_values(b, o_bud, 4, [S(note) if note else ""]),
            # _Calc G:L helper table that feeds the dashboard charts
            rq_insert_cells(k, o_calc, 7, o_calc, 12),
            rq_copy(k, (o_calc - 1, 7, o_calc - 1, 12), (o_calc, 7, o_calc, 12)),
            rq_values(k, o_calc, 7, [S(name)]),
            # Dashboard category detail table
            rq_insert_cells(d, o_dash, 2, o_dash, 11),
            rq_copy(d, (o_dash - 1, 2, o_dash - 1, 11), (o_dash, 2, o_dash, 11)),
            rq_copy(d, (o_dash - 1, 2, o_dash - 1, 11), (o_dash, 2, o_dash, 11),
                    "PASTE_CONDITIONAL_FORMATTING"),
            rq_values(d, o_dash, 2, [S(name)]),
        ]
        self.batch(reqs)
        self.check_integrity(repair=True)
        return color

    # -- transactions ------------------------------------------------------------
    def tx_rows(self):
        type_of = {c["sub"]: c["type"] for c in self.categories()}
        rows = pad(self.get("Transactions", "A4:G"), 7)
        out = []
        for i, r in enumerate(rows):
            if not r[2] or not isinstance(r[5], (int, float)):
                continue
            out.append({"row": TX_FIRST + i, "date": str(r[0]), "cat": str(r[2]), "sub": str(r[3]),
                        "desc": str(r[4]), "amount": float(r[5]),
                        "type": str(r[6]) or type_of.get(str(r[3]), "")})
        return out

    def tx_end(self):
        """Last row covered by the Transactions named ranges."""
        nr = self.named().get("TxAmt")
        return nr["range"].get("endRowIndex", 0) if nr else 621

    def _tx_formulas(self):
        """(template row, Month formula, Type formula) taken from a real formula row."""
        rows = pad(self.get("Transactions", "B4:G60", formulas=True), 6)
        for i, r in enumerate(rows):
            if str(r[0]).startswith("=") and str(r[5]).startswith("="):
                return 4 + i, str(r[0]), str(r[5])
        n = max([c["row"] for c in self.categories()] or [27])
        b = '=IF(A4="","",LEFT(A4,7))'
        g = (f'=IF(D4<>"",IFERROR(INDEX(Categories!$D$4:$D${n},MATCH(D4,Categories!$B$4:$B${n},0)),'
             f'IFERROR(INDEX(Categories!$D$4:$D${n},MATCH(C4,Categories!$A$4:$A${n},0)),"")),'
             f'IF(C4<>"",IFERROR(INDEX(Categories!$D$4:$D${n},MATCH(C4,Categories!$A$4:$A${n},0)),""),""))')
        return 4, b, g

    def plan_tx_row(self, date):
        """Where an entry for `date` goes. Returns (sheet row, insert_new_row)."""
        rows = pad(self.get("Transactions", "A4:G"), 7)
        n = len(rows)

        def at(i):
            return rows[i] if i < n else [""] * 7

        def blank(i):
            r = at(i)
            return all(r[k] == "" for k in (0, 2, 3, 4, 5))

        block = [i for i in range(n) if str(rows[i][0]) == date]
        if block:
            free = next((i for i in block if at(i)[2] == "" and at(i)[5] == ""), None)
            if free is not None:                        # an empty row of that day: use it
                return TX_FIRST + free, False
            base = max(block)                           # after the last entry of that day
        else:
            before = [i for i in range(n) if rows[i][0] != "" and str(rows[i][0]) < date]
            base = max(before) if before else -1        # after the last earlier day
        cand = base + 1
        if blank(cand):                                 # an unused formula row sits right there
            return TX_FIRST + cand, False
        return TX_FIRST + cand, True

    def add_transaction(self, date, cat, sub, desc, amount):
        """Writes one entry into its date block, adding a row when that day is already full.
        Returns (row, inserted)."""
        self.guard()
        ws = self.ws("Transactions")
        sid = ws.id
        row, insert = self.plan_tx_row(date)
        trow, bf, gf = self._tx_formulas()
        reqs = []
        if insert:
            t = row - 1 if row - 1 >= TX_FIRST else row + 1
            reqs += [rq_insert_rows(sid, row), rq_copy(sid, (t, 1, t, 7), (row, 1, row, 7))]
        elif row > ws.row_count:
            ws.add_rows(max(50, row - ws.row_count + 50))
        reqs += [rq_values(sid, row, 1, [S(date)]),
                 rq_values(sid, row, 2, [shift_formula(bf, trow, row)]),
                 rq_values(sid, row, 3, [S(cat), S(sub), S(desc) if desc else "", amount,
                                         shift_formula(gf, trow, row)])]
        end = self.tx_end()
        if row > end:                                   # outside the named ranges: extend them
            nr = self.named()
            for name in TX_NAMES:
                if name in nr:
                    rg = dict(nr[name]["range"])
                    rg["endRowIndex"] = row
                    reqs.append({"updateNamedRange": {"namedRange": {
                        "namedRangeId": nr[name]["namedRangeId"], "name": name, "range": rg},
                        "fields": "range"}})
        self.batch(reqs)
        return row, insert

    def find_tx_row(self, rec):
        """Row of an entry, found by content (rows move when other entries are inserted)."""
        rows = pad(self.get("Transactions", "A4:F"), 6)
        hits = [4 + i for i, r in enumerate(rows)
                if str(r[0]) == rec["date"] and str(r[2]) == rec["cat"] and str(r[3]) == rec["sub"]
                and str(r[4]) == rec["desc"] and abs(num(r[5]) - rec["amount"]) < 0.005]
        if not hits:
            raise ValueError("I could not find that entry any more. It may have been changed or "
                             "removed in the sheet.")
        return min(hits, key=lambda r: abs(r - rec.get("row", r)))

    def clear_tx(self, rec):
        """Empties Category..Amount of the entry; Date, Month and Type are left alone."""
        row = self.find_tx_row(rec)
        self.ws("Transactions").batch_clear([f"C{row}:F{row}"])
        return row

    def restore_side(self, side):
        if not side:
            return
        sheet = "Debt Tracker" if side["kind"] == "debt" else "Goals"
        items = self.debts() if side["kind"] == "debt" else self.goals()
        it = same_item(items, side)
        if it:
            self.put(sheet, {f"C{it['row']}": side["old"]})

    def order_issues(self):
        """Rows whose date is earlier than the date above them."""
        rows = pad(self.get("Transactions", "A4:A"), 1)
        issues, prev = [], ""
        for i, r in enumerate(rows):
            d = str(r[0])
            if not d:
                continue
            if prev and d < prev:
                issues.append((4 + i, d, prev))
            prev = max(prev, d)
        return issues

    def hardcoded_types(self):
        rows = pad(self.get("Transactions", "A4:G", formulas=True), 7)
        return [4 + i for i, r in enumerate(rows) if r[2] and not str(r[6]).startswith("=")]

    def fix_types(self):
        trow, _, gf = self._tx_formulas()
        sid = self.ws("Transactions").id
        rows = self.hardcoded_types()
        self.batch([rq_values(sid, r, 7, [shift_formula(gf, trow, r)]) for r in rows])
        return len(rows)

    # -- debts -------------------------------------------------------------------
    def debts(self):
        rows = pad(self.get("Debt Tracker", "A4:I"), 9)
        out = []
        for i, r in enumerate(rows):
            if str(r[0]).strip().upper() == "TOTAL":
                break
            if r[0]:
                out.append({"row": 4 + i, "name": str(r[0]), "original": num(r[1]),
                            "current": num(r[2]), "minpay": num(r[3]), "rate": num(r[4]),
                            "due": parse_due(r[8])})
        return out

    def _debt_total_row(self):
        for i, r in enumerate(pad(self.get("Debt Tracker", "A4:A"), 1)):
            if str(r[0]).strip().upper() == "TOTAL":
                return 4 + i
        return None

    def fix_debt_totals(self):
        tr = self._debt_total_row()
        if tr is None:
            return None
        last = tr - 1
        want = {f"{c}{tr}": f"=SUM({c}4:{c}{last})" for c in "BCDF"}
        want[f"G{tr}"] = f"=IFERROR(F{tr}/B{tr},0)"
        cur = pad(self.get("Debt Tracker", f"B{tr}:G{tr}", formulas=True), 6)[0]
        have = dict(zip("BCDEFG", cur))
        fix = {a: f for a, f in want.items() if str(have[a[0]]).replace(" ", "") != f}
        self.put("Debt Tracker", fix, user_entered=True)
        return tr

    def add_debt(self, name, original, current, minpay, rate, due):
        """New debt as the LAST debt, inserted inside the range so totals and charts grow."""
        self.guard()
        debts = self.debts()
        tr = self._debt_total_row()
        if not debts or tr is None:
            raise LayoutError("Could not find the debt rows and the TOTAL row in Debt Tracker.")
        sid = self.ws("Debt Tracker").id
        last = debts[-1]["row"]
        # Insert above the last debt (so every range covering the table expands), duplicate the
        # old last debt into the gap, then write the new debt into the old last debt's row.
        self.batch([rq_insert_rows(sid, last),
                    rq_copy(sid, (last + 1, 1, last + 1, 9), (last, 1, last, 9)),
                    rq_values(sid, last + 1, 1, [S(name), original, current, minpay, rate]),
                    rq_values(sid, last + 1, 9, [due])])
        self.fix_debt_totals()
        self.check_integrity(repair=True)

    # -- goals -------------------------------------------------------------------
    def goals(self):
        rows = pad(self.get("Goals", "A4:D"), 4)
        return [{"row": 4 + i, "name": str(r[0]), "target": num(r[1]), "current": num(r[2]),
                 "date": str(r[3])} for i, r in enumerate(rows) if r[0]]

    def add_goal(self, name, target, current, date):
        self.guard()
        goals = self.goals()
        if not goals:
            raise LayoutError("There is no existing goal row to copy the formulas from.")
        sid = self.ws("Goals").id
        last = goals[-1]["row"]
        self.batch([rq_insert_rows(sid, last),
                    rq_copy(sid, (last + 1, 1, last + 1, 7), (last, 1, last, 7)),
                    rq_values(sid, last + 1, 1, [S(name), target, current, S(date) if date else ""])])
        self.check_integrity(repair=True)

    # -- bills (Dashboard table) ---------------------------------------------------
    def bills_layout(self):
        rows = pad(self.get("Dashboard", "B50:H90"), 7)
        hdr = sec = None
        for i, r in enumerate(rows):
            if hdr is None and str(r[0]).strip().lower() == "bill" and str(r[2]).strip().lower().startswith("due"):
                hdr = 50 + i
            elif hdr is not None and sec is None and "debt payoff" in str(r[0]).lower():
                sec = 50 + i
        if hdr is None or sec is None:
            raise LayoutError("Could not find the bills table on the Dashboard.")
        return hdr, sec

    def bills(self):
        hdr, sec = self.bills_layout()
        rows = pad(self.get("Dashboard", f"B{hdr + 1}:H{sec - 1}"), 7)
        return [{"row": hdr + 1 + i, "name": str(r[0]), "due": parse_due(r[2]), "amount": num(r[3]),
                 "paid": str(r[5]).strip().lower() == "yes"} for i, r in enumerate(rows) if r[0]]

    def add_bill(self, name, due, amount):
        """Fills the next free slot of the bills table (adding a row above the spacer when full),
        copying format, merged cells, Yes/No dropdown, status formula and conditional formats."""
        self.guard()
        hdr, sec = self.bills_layout()
        first = hdr + 1
        sid = self.ws("Dashboard").id
        names = pad(self.get("Dashboard", f"B{first}:B{sec - 1}"), 1)
        names += [[""]] * (sec - first - len(names))
        free = next((first + i for i in range(sec - first - 1) if names[i][0] == ""), None)
        reqs = []
        if free is None:
            row = sec - 1                      # the spacer row becomes a bill row, spacer moves down
            reqs.append(rq_insert_rows(sid, row))
        else:
            row = free
        src, dst = (first, 2, first, 11), (row, 2, row, 11)
        reqs += [rq_copy(sid, src, dst),
                 rq_copy(sid, src, dst, "PASTE_DATA_VALIDATION"),
                 rq_copy(sid, src, dst, "PASTE_CONDITIONAL_FORMATTING"),
                 rq_values(sid, row, 2, [S(name)]),
                 rq_values(sid, row, 4, [due, amount]),
                 rq_values(sid, row, 7, ["No"])]
        self.batch(reqs)

    def mark_bill(self, row, paid=True):
        self.put("Dashboard", {f"G{row}": "Yes" if paid else "No"})

    def reset_bills(self):
        for b in self.bills():
            if b["paid"]:
                self.mark_bill(b["row"], False)

    # -- budget --------------------------------------------------------------------
    def budgets(self):
        """Budget rows. `cat` is the category the row stands for (so a row still called 'Debt Payments' counts the
        Debt category); `label` is what the sheet says."""
        rows = pad(self.get("Budget Setup", "A5:C"), 3)
        names = sorted({c["cat"] for c in self.categories()})
        out = []
        for i, r in enumerate(rows):
            if str(r[0]).strip().upper().startswith("TOTAL"):
                break
            if r[0]:
                label = str(r[0])
                out.append({"row": 5 + i, "cat": match_category(label, names) or label, "label": label,
                            "amount": num(r[2])})
        return out

    def budget_is_formula(self, row):
        v = pad(self.get("Budget Setup", f"C{row}", formulas=True), 1)[0][0]
        return str(v).startswith("=")

    def set_budget(self, row, cat, amount):
        """Expense budgets are stored negative and Income positive, like the existing rows."""
        self.put("Budget Setup", {f"C{row}": amount if cat == "Income" else -abs(amount)})

    def rename_budget_label(self, row, old, new):
        """Writes the category's name where the dashboard looks the budget row up: Budget Setup, _Calc and Dashboard."""
        self.put("Budget Setup", {f"A{row}": S(new)})
        calc = pad(self.get("_Calc", "G2:G"), 1)
        for i, r in enumerate(calc):
            if str(r[0]) == old:
                self.put("_Calc", {f"G{2 + i}": S(new)})
        dash = pad(self.get("Dashboard", "B60:B140"), 1)
        for i, r in enumerate(dash):
            if str(r[0]) == old:
                self.put("Dashboard", {f"B{60 + i}": S(new)})

    # -- dashboard month selector ----------------------------------------------------
    def _selmonth_cell(self):
        nr = self.named().get("SelMonth")
        if nr:
            rg = nr["range"]
            title = self.sheet_title(rg.get("sheetId", 0)) or "Dashboard"
            return title, rowcol_to_a1(rg.get("startRowIndex", 0) + 1, rg.get("startColumnIndex", 0) + 1)
        return "Dashboard", "C5"

    def get_dashboard_month(self):
        title, cell = self._selmonth_cell()
        v = self.get(title, cell)
        return str(v[0][0]) if v and v[0] else ""

    def set_dashboard_month(self, month):
        title, cell = self._selmonth_cell()
        self.put(title, {cell: month})

    def set_anchor(self, date):
        self.put("_Calc", {"A1000": date})

    # -- reads for reports -------------------------------------------------------------
    def snapshot(self, light=False):
        """Everything the reports need. `light` skips debts, goals and bills."""
        snap = {"cats": self.categories(force=True), "txs": self.tx_rows(),
                "budgets": self.budgets(), "debts": [], "goals": [], "bills": []}
        if not light:
            snap.update(debts=self.debts(), goals=self.goals(), bills=self.bills())
        return snap

    # -- integrity -----------------------------------------------------------------------
    def check_integrity(self, repair=False):
        """Verifies that named ranges, totals, charts and formulas cover every row, and fixes them."""
        issues, reqs = [], []
        nr = self.named(force=True)
        meta = self.meta()
        titles = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}

        def want_end(name, end_row):
            n = nr.get(name)
            if not n:
                issues.append(f"Named range {name} is missing.")
                return
            rg = dict(n["range"])
            if rg.get("endRowIndex", 0) != end_row:
                issues.append(f"{name} ends at row {rg.get('endRowIndex', 0)}, should be {end_row}.")
                rg["endRowIndex"] = end_row
                reqs.append({"updateNamedRange": {"namedRange": {
                    "namedRangeId": n["namedRangeId"], "name": name, "range": rg}, "fields": "range"}})

        cat_rows = pad(self.get("Categories", "A4:D"), 4)
        cats_end = 4 + max((i for i, r in enumerate(cat_rows) if r[0] or r[1]), default=0)
        top = pad(self.get("Categories", "F4:F"), 1)
        top_end = 4 + max((i for i, r in enumerate(top) if r[0]), default=0)
        for name in ("CatList", "SubList"):
            want_end(name, cats_end)
        want_end("TopCatList", top_end)
        bud = self.budgets()
        if bud:
            for name in ("BudgetCat", "BudgetAmt"):
                want_end(name, bud[-1]["row"])
        tx_ends = {nr[n]["range"].get("endRowIndex", 0) for n in TX_NAMES if n in nr}
        if len(tx_ends) > 1:
            issues.append("Transactions named ranges end at different rows.")
            for n in TX_NAMES:
                want_end(n, max(tx_ends))

        def align(title, start_row, end_row, cols=None):
            sid = titles.get(title)
            for sheet in meta.get("sheets", []):
                for ch in sheet.get("charts", []):
                    changed = []

                    def fix(s):
                        if (s.get("sheetId", 0) == sid and s.get("startRowIndex", 0) == start_row - 1
                                and s.get("endRowIndex", 0) - s.get("startRowIndex", 0) > 1
                                and (cols is None or s.get("startColumnIndex", 0) in cols)
                                and s.get("endRowIndex", 0) != end_row):
                            s["endRowIndex"] = end_row
                            changed.append(s)

                    spec = ch["spec"]
                    _walk_sources(spec, fix)
                    if changed:
                        issues.append(f"A chart on '{sheet['properties']['title']}' did not cover "
                                      f"every {title} row.")
                        reqs.append({"updateChartSpec": {"chartId": ch["chartId"], "spec": spec}})

        debts = self.debts()
        if debts:
            align("Debt Tracker", 4, debts[-1]["row"])
        goals = self.goals()
        if goals:
            align("Goals", 4, goals[-1]["row"])
        calc = [str(r[0]) for r in pad(self.get("_Calc", "G2:G"), 1)]
        if calc:
            align("_Calc", 2, 1 + len([c for c in calc if c]), cols={6, 7, 8})

        # a budget row must carry its category's exact name (Budget Setup, _Calc and the Dashboard table all look it up)
        for b in bud:
            if b["label"] != b["cat"] and b["cat"] in {c["cat"] for c in self.categories()}:
                issues.append(f"Budget Setup row {b['row']} is called '{b['label']}' but the category is '{b['cat']}', "
                              "so its spending was never counted.")
                if repair:
                    self.rename_budget_label(b["row"], b["label"], b["cat"])
        # formulas that spell out the Categories range must all end on the same row
        sample = [str(pad(self.get("Transactions", "G4", formulas=True), 1)[0][0]),
                  str(pad(self.get("Budget Setup", "B5", formulas=True), 1)[0][0])]
        ends = {int(x) for s in sample for x in re.findall(r"Categories!\$[A-D]\$4:\$[A-D]\$(\d+)", s)}
        if ends and ends != {cats_end}:
            issues.append(f"Formulas read Categories up to row {sorted(ends)} but the list ends at row {cats_end}.")
            reqs.append({"findReplace": {"find": r"(Categories!\$[A-D]\$4:\$[A-D]\$)\d+",
                                         "replacement": f"$1{cats_end}", "allSheets": True,
                                         "includeFormulas": True, "searchByRegex": True}})
        if repair and reqs:
            self.batch(reqs)
        return issues

    def setup(self):
        rep = []
        hdr = self.get("Debt Tracker", "I3")
        if not (hdr and hdr[0] and hdr[0][0]):
            self.put("Debt Tracker", {"I3": "Due Day"})
            rep.append("Added a 'Due Day' column (I) to Debt Tracker. Fill in the Jalali day of the "
                       "month for each debt to get reminders.")
        tr = self.fix_debt_totals()
        if tr:
            rep.append(f"Debt Tracker totals (row {tr}) now cover every debt.")
        issues = self.check_integrity(repair=True)
        rep += [f"Repaired: {i}" for i in issues]
        self.set_anchor(fmt(today_j()))
        rep.append("Updated the Goals 'today' anchor (_Calc!A1000).")
        bad = self.hardcoded_types()
        if bad:
            rep.append(f"{len(bad)} Transactions rows have a typed (non-formula) Type. Run /fixtypes "
                       "to turn them back into formulas.")
        return rep
