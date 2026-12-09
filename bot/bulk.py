"""Bulk update of one section of the sheet from an uploaded .xlsx file (the /bulk command).

How it works
  1. The headers of the section are read live from the main sheet. The uploaded workbook must have
     a header row that matches them exactly (same labels, same order).
  2. The person picks which columns identify a row (the "key"). Each row of the file is found in
     the sheet by those columns; the other input columns are updated.
  3. Nothing is written until a preview has been confirmed. Formula columns (Month, Type, the
     progress columns ...) are never written, blank cells in the file never erase anything, and
     every new value is checked (categories must exist, numbers must be numbers, ...).
  4. Before writing, the current table is sent back as a backup workbook, and the update can be
     undone afterwards.
Rows are never inserted or deleted here, so no named range, chart or formula can break.
"""
import csv
import io
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import jdatetime
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter as L

from sheets import LayoutError, rq_color_cell, rq_values
from util import S, csv_safe, esc, money, norm, pad, parse_date_info, parse_due, shift_formula, valid_hex

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_FILE_ROWS = 20000
MAX_FILE_COLS = 60
MAX_TEXT = 500
UNDO_MAX_CELLS = 20000
CHUNK = 400                       # requests per batchUpdate call
POSITION = "#"                    # pseudo key: the row's position in the table


class UploadError(Exception):
    """The uploaded file cannot be used; the message is shown to the person."""


class StaleError(Exception):
    """The sheet changed between the preview and the update."""


class PartialError(Exception):
    """The write failed part-way. `rec` is the undo record for what was already written."""

    def __init__(self, rec, written, total, cause):
        super().__init__(str(cause))
        self.rec, self.written, self.total = rec, written, total


def blank(v):
    return v is None or str(v).strip() == ""


def canon(s):
    return re.sub(r"\s+", " ", str(s).replace("\u00a0", " ").strip()).lower()


# ----------------------------------------------------------------------------------------------
# Sections
# ----------------------------------------------------------------------------------------------
def _has(*names):
    return lambda v: any(not blank(v.get(n)) for n in names)


def _all(*names):
    return lambda v: all(not blank(v.get(n)) for n in names)


SECTIONS = {
    "transactions": dict(
        label="Transactions", sheet="Transactions", hdr=3, first=4, c1=1, c2=26, contiguous=True,
        key=["Date", "Description"], computed={"Month", "Type"}, stop=None,
        kinds={"Date": "date", "Amount": "number", "Category": "cat", "Sub-category": "sub", "Description": "text"},
        is_data=_has("Category", "Amount")),
    "categories": dict(
        label="Categories", sheet="Categories", hdr=3, first=4, c1=1, c2=26, contiguous=True,
        key=["Category", "Sub-category"], computed=set(), stop=None,
        kinds={"Color (hex)": "hex", "Type": "type", "Category": "text", "Sub-category": "text"},
        is_data=_all("Category", "Sub-category")),
    "budget": dict(
        label="Budget Setup", sheet="Budget Setup", hdr=4, first=5, c1=1, c2=26, contiguous=True,
        key=["Category"], computed={"Type"}, stop="TOTAL",
        kinds={"Category": "cat", "Monthly Budget": "budget", "Notes": "text"},
        is_data=_has("Category")),
    "debts": dict(
        label="Debt Tracker", sheet="Debt Tracker", hdr=3, first=4, c1=1, c2=26, contiguous=True,
        key=["Debt Name"], computed={"Total Paid", "% Paid Off", "Status"}, stop="TOTAL",
        kinds={"Debt Name": "text", "Original Balance": "money", "Current Balance": "money",
               "Min. Payment": "money", "Interest Rate": "rate", "Due Day": "day"},
        is_data=_has("Debt Name")),
    "goals": dict(
        label="Goals", sheet="Goals", hdr=3, first=4, c1=1, c2=26, contiguous=True,
        key=["Goal Name"], computed={"% Complete", "Days Remaining", "Status"}, stop=None,
        kinds={"Goal Name": "text", "Target Amount": "money", "Current Amount": "money", "Target Date": "date"},
        is_data=_has("Goal Name")),
    "bills": dict(
        label="Dashboard bills", sheet="Dashboard", hdr=None, first=None, c1=2, c2=11, contiguous=False,
        key=["Bill"], computed={"Status"}, stop=None,
        kinds={"Bill": "text", "Due Day": "day", "Amount": "money", "Paid?": "yesno"},
        is_data=_has("Bill")),
}
ORDER = ["transactions", "categories", "budget", "debts", "goals", "bills"]
NOTES = {
    "transactions": "Date changes do not move rows; run /checkorder afterwards if you change dates.",
    "categories": "Renaming a category or sub-category here does not rename it in existing entries.",
    "budget": "Budgets keep the sheet's sign convention (expenses negative, Income positive).",
    "debts": "Interest Rate is a fraction, for example 0.03 for 3%.",
    "goals": "Dates may be Jalali or Gregorian; they are stored as Jalali.",
    "bills": "Due Day may be written as 10 or 10th.",
}


# ----------------------------------------------------------------------------------------------
# Reading the live section from the sheet
# ----------------------------------------------------------------------------------------------
def read_table(sheet, key):
    sec = SECTIONS[key]
    name = sec["sheet"]
    if key == "bills":
        hdr, sec_row = sheet.bills_layout()
        first, last = hdr + 1, sec_row - 2
    else:
        hdr, first, last = sec["hdr"], sec["first"], None
    c1, c2 = sec["c1"], sec["c2"]
    row = pad(sheet.get(name, f"{L(c1)}{hdr}:{L(c2)}{hdr}"), c2 - c1 + 1)
    row = row[0] if row else []
    cols = []
    for i, v in enumerate(row):
        label = str(v).strip()
        if label:
            cols.append((label, c1 + i))
        elif sec["contiguous"]:
            break
    if not cols:
        raise LayoutError(f"I cannot find the header row of {sec['label']} (row {hdr}).")
    maxc = cols[-1][1]
    width = maxc - c1 + 1
    rng = f"{L(c1)}{first}:{L(maxc)}{last or ''}"
    vals = pad(sheet.get(name, rng), width)
    frm = pad(sheet.get(name, rng, formulas=True), width)
    headers = [h for h, _ in cols]
    colno = dict(cols)
    rows, data_idx = [], []
    for i, r in enumerate(vals):
        if sec["stop"] and str(r[0]).strip().upper().startswith(sec["stop"]):
            break                                       # the TOTAL row and anything below is not data
        v = {h: (r[colno[h] - c1] if colno[h] - c1 < len(r) else "") for h in headers}
        if sec["is_data"](v):
            rows.append({"row": first + i, "vals": v})
            data_idx.append(i)
    computed = set(sec["computed"])
    for h, c in cols:                                   # a formula in the first data rows marks a computed column
        j = c - c1
        if any(i < len(frm) and len(frm[i]) > j and str(frm[i][j]).startswith("=") for i in data_idx[:12]):
            computed.add(h)
    typed = set()
    if key == "transactions" and "Type" in colno:       # rows whose Type was typed over the formula
        t = L(colno["Type"])
        for i, r in enumerate(pad(sheet.get(name, f"{t}{first}:{t}", formulas=True), 1)):
            if not blank(r[0]) and not str(r[0]).startswith("="):
                typed.add(first + i)
    return {"key": key, "sheet": name, "hdr_row": hdr, "first_row": first, "cols": cols, "colno": colno,
            "headers": headers, "computed": computed, "rows": rows, "typed_rows": typed}


def build_ctx(sheet):
    """What new values are checked against: categories, sub-categories, types."""
    cats = sheet.categories(force=True)
    types = [str(r[0]) for r in pad(sheet.get("Categories", "H4:H"), 1) if not blank(r[0])] or \
        ["Income", "Expense", "Debt", "Savings"]
    return {"cats": {canon(c["cat"]): c["cat"] for c in cats},
            "subs": {canon(c["sub"]): c["sub"] for c in cats},
            "pairs": {(canon(c["cat"]), canon(c["sub"])): (c["cat"], c["sub"]) for c in cats},
            "types": {canon(t): t for t in types}}


# ----------------------------------------------------------------------------------------------
# Excel files: export (also used as the backup) and import
# ----------------------------------------------------------------------------------------------
def export_xlsx(table):
    wb = Workbook()
    ws = wb.active
    ws.title = table["sheet"][:31]
    ws.append(table["headers"])
    for r in table["rows"]:
        ws.append([None if blank(r["vals"][h]) else r["vals"][h] for h in table["headers"]])
    for i, h in enumerate(table["headers"], 1):
        ws.column_dimensions[L(i)].width = max(14, len(h) + 4)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _diagnose(expected, rows):
    """Explain why no header row matched: show the closest row and what differs."""
    best, best_hits = None, 0
    exp = [canon(h) for h in expected]
    for i, r in enumerate(rows[:130], 1):
        labels = [str(v).strip() for v in r if not blank(v)]
        hits = len({canon(x) for x in labels} & set(exp))
        if hits > best_hits:
            best, best_hits = (i, labels), hits
    shown = " | ".join(expected)
    if not best or best_hits < 2:
        return (f"I could not find the header row. The first row with data must read exactly:\n{shown}")
    i, labels = best
    got = [canon(x) for x in labels]
    missing = [h for h in expected if canon(h) not in got]
    extra = [x for x in labels if canon(x) not in exp]
    out = [f"Row {i} is the closest to the header row, but it does not match exactly."]
    if missing:
        out.append("Missing: " + ", ".join(missing))
    if extra:
        out.append("Not expected: " + ", ".join(extra))
    if not missing and not extra:
        out.append("The columns are in a different order.")
    out.append("It must read exactly:\n" + shown)
    return "\n".join(out)


def read_upload(data, key, headers):
    """Parses the workbook. Returns {'sheet','hdr_row','rows':[{'idx','vals'}]} or raises UploadError."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("That file is larger than 5 MB.")
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise UploadError("I could not open that file. Please send a normal .xlsx workbook "
                          "(Excel or Google Sheets, File > Download > Microsoft Excel).")
    want = SECTIONS[key]["sheet"].lower()
    names = wb.sheetnames
    pick = next((n for n in names if n.strip().lower() == want), None)
    if pick is None and len(names) == 1:
        pick = names[0]
    if pick is None:
        raise UploadError(f"The workbook has the sheets: {', '.join(names)}. None is named "
                          f"'{SECTIONS[key]['sheet']}'. Keep one sheet, or give it that name.")
    try:
        all_rows = list(wb[pick].iter_rows(min_row=1, max_row=MAX_FILE_ROWS + 150,
                                           max_col=MAX_FILE_COLS, values_only=True))
        wb.close()
    except Exception:                                   # damaged or booby-trapped XML, for example
        raise UploadError("That workbook is damaged or not a normal Excel file, so I did not read it.")
    exp = [canon(h) for h in headers]
    hdr_i = hdr_cols = None
    for i, r in enumerate(all_rows[:130]):
        cells = [(c, v) for c, v in enumerate(r) if not blank(v)]
        if [canon(v) for _, v in cells] == exp:
            hdr_i, hdr_cols = i, [c for c, _ in cells]
            break
    if hdr_i is None:
        raise UploadError(_diagnose(headers, all_rows))
    rows = []
    for j, r in enumerate(all_rows[hdr_i + 1:], hdr_i + 2):
        vals = {h: (r[c] if c < len(r) else None) for h, c in zip(headers, hdr_cols)}
        if all(blank(v) for v in vals.values()):
            continue
        rows.append({"idx": j, "vals": vals})
    return _finish_upload(rows, key, headers, pick, hdr_i + 1)


# ----------------------------------------------------------------------------------------------
# Text input: a .txt / .csv / .tsv file or a message pasted into the chat
#   Same strict rule as Excel: a header row that equals the sheet's header row. When the text has no
#   header row at all (plain sentences, a list typed by hand) Gemini may structure it into the section's
#   columns; every value it returns still goes through the same checks and the same preview.
# ----------------------------------------------------------------------------------------------
class NoHeader(UploadError):
    """The text has nothing that looks like the header row, so it may be free text (Gemini can try)."""


AI_MAX_CHARS = 12000
AI_MAX_ROWS = 150
DELIMS = ("\t", "|", ";", ",")


def decode_text(data):
    """Bytes of a text file as text. UTF-8 (with or without BOM), UTF-16 and Windows Persian (cp1256)."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "cp1256"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _split(line, delim):
    if delim == "|":
        t = line.strip()
        if t.startswith("|"):
            t = t[1:]
        if t.endswith("|"):
            t = t[:-1]
        return [c.strip() for c in t.split("|")]
    return [c.strip() for c in next(csv.reader([line], delimiter=delim, skipinitialspace=True), [])]


def _is_rule(cells):
    """The '---|---' line under a markdown table header."""
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c) or c == "" for c in cells)


def read_text(text, key, headers):
    """Parses delimited text whose header line equals `headers`. Returns the same shape as read_upload.
    Raises NoHeader when no line looks like a header, UploadError when one does but is wrong."""
    if len(text) > MAX_UPLOAD_BYTES:
        raise UploadError("That text is larger than 5 MB.")
    lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    exp = [canon(h) for h in headers]
    for delim in DELIMS:
        for i, line in enumerate(lines[:130]):
            if delim not in line:
                continue
            cells = _split(line, delim)
            if [canon(c) for c in cells if not blank(c)] == exp:
                keep = [j for j, c in enumerate(cells) if not blank(c)]
                return _text_rows(lines[i + 1:], i + 2, delim, keep, key, headers)
    # No exact header. Is there a line that is clearly meant as one? Then it is a mistake to report, not free text.
    best_rows = max(([_split(ln, d) for ln in lines[:130] if d in ln] for d in DELIMS),
                    key=lambda rs: max([len({canon(c) for c in r if not blank(c)} & set(exp)) for r in rs] or [0]))
    if best_rows and max(len({canon(c) for c in r if not blank(c)} & set(exp)) for r in best_rows) >= 2:
        raise UploadError(_diagnose(headers, best_rows))
    raise NoHeader("I could not find the header row in that text. The first line must read exactly:\n"
                   + " | ".join(headers) + "\n(columns separated by a tab, | or ;)")


def _text_rows(lines, first_no, delim, keep, key, headers):
    rows = []
    for n, line in enumerate(lines, first_no):
        if blank(line):
            continue
        cells = _split(line, delim)
        if _is_rule(cells):
            continue
        split_amount = delim == "," and any(re.fullmatch(r"\d{3}", cells[j]) and re.fullmatch(r"[-+]?\d{1,3}", cells[j - 1])
                                            for j in range(1, len(cells)))
        if split_amount or (len(cells) > len(keep) and any(not blank(c) for c in cells[len(keep):])):
            raise UploadError(f"Line {n} has {len(cells)} values but the header has {len(keep)} columns.\n"
                              "If an amount has thousand separators and the columns are separated by commas, "
                              "write the amount without them (1250000), or separate the columns with a tab, | or ;.")
        vals = {h: (cells[j] if j < len(cells) and not blank(cells[j]) else None) for h, j in zip(headers, keep)}
        if all(blank(v) for v in vals.values()):
            continue
        rows.append({"idx": n, "vals": vals})
    return _finish_upload(rows, key, headers, "text", first_no - 1)


def _finish_upload(rows, key, headers, sheet_name, hdr_row):
    if len(rows) > MAX_FILE_ROWS:
        raise UploadError(f"The file has more than {MAX_FILE_ROWS} rows.")
    sec = SECTIONS[key]
    out = []
    for r in rows:                                       # same row filter as the live table
        first = str(r["vals"][headers[0]] or "").strip().upper()
        if sec["stop"] and first.startswith(sec["stop"]):
            break
        if sec["is_data"](r["vals"]):
            out.append(r)
    return {"sheet": sheet_name, "hdr_row": hdr_row, "rows": out}


def ai_system(key, table, ctx):
    """The short instruction for Gemini when the text has no header row."""
    sec = SECTIONS[key]
    cols = [h + (" (formula, leave empty)" if h in table["computed"] else "") for h in table["headers"]]
    parts = [f"Turn the user's text into rows for the spreadsheet section '{sec['label']}'.",
             "Columns, in this order: " + " | ".join(cols) + ".",
             'Reply with JSON only: {"rows":[["value","value",...]]}. One array per row, one string per column, '
             "in that exact order. Copy values as written; use an empty string when the text does not say. "
             "Never invent values. Skip lines that are not data."]
    kinds = sec["kinds"]
    if any(kinds.get(h) in ("cat", "sub") for h in table["headers"]):
        names = sorted({v for v in ctx["cats"].values()})[:60]
        parts.append("Use the closest of these category names when the text names one: " + "; ".join(names) + ".")
    if key == "transactions":
        pairs = sorted({f"{c}/{s}" for c, s in ctx["pairs"].values()})[:90]
        parts.append("Sub-category must belong to its category. Pairs: " + "; ".join(pairs) + ".")
    if any(kinds.get(h) == "type" for h in table["headers"]):
        parts.append("Type is one of: " + ", ".join(ctx["types"].values()) + ".")
    return " ".join(parts)


AI_SCHEMA = {"type": "OBJECT", "properties": {"rows": {"type": "ARRAY", "items": {
    "type": "ARRAY", "items": {"type": "STRING"}}}}, "required": ["rows"]}


def rows_from_ai(data, key, headers):
    """Turns Gemini's {'rows': [[...]]} into the upload shape. Raises UploadError when it gave nothing usable."""
    raw = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        raise UploadError("Gemini did not return rows I can use.")
    rows = []
    for n, r in enumerate(raw[:AI_MAX_ROWS], 1):
        if not isinstance(r, list):
            continue
        cells = [("" if c is None else str(c).strip()) for c in r][:len(headers)]
        cells += [""] * (len(headers) - len(cells))
        vals = {h: (c if c else None) for h, c in zip(headers, cells)}
        if all(blank(v) for v in vals.values()):
            continue
        rows.append({"idx": n, "vals": vals})
    up = _finish_upload(rows, key, headers, "text (read by Gemini)", 0)
    if not up["rows"]:
        raise UploadError("Gemini found no rows for this section in that text.")
    return up


# ----------------------------------------------------------------------------------------------
# Reading and checking values
# ----------------------------------------------------------------------------------------------
def to_number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None
    t = norm(str(v)).replace(",", "").replace("\u066c", "").replace("\u066b", ".").replace(" ", "")
    try:
        return float(t)
    except ValueError:
        return None


def text_of(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).replace("\u00a0", " ").strip()


def jalali_of(v):
    """A date cell (real date, Excel serial, or text in either calendar) as a Jalali 'yyyy-mm-dd'."""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return f"{jdatetime.date.fromgregorian(date=v):%Y-%m-%d}"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if 20000 < v < 80000:                                    # an Excel serial date number
            d = date(1899, 12, 30) + timedelta(days=int(v))
            return f"{jdatetime.date.fromgregorian(date=d):%Y-%m-%d}"
        return None
    s = norm(str(v))
    if not re.fullmatch(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", s):   # full dates only; no "day of today" here
        return None
    info = parse_date_info(s)
    return info[0] if info else None


def coerce(kind, v, ctx):
    """(value, None) or (None, reason). `v` is not blank."""
    if kind == "text":
        t = text_of(v)
        return (t, None) if len(t) <= MAX_TEXT else (None, f"text is longer than {MAX_TEXT} characters")
    if kind in ("number", "money", "budget"):
        n = to_number(v)
        if n is None:
            return None, "not a number"
        if kind == "money" and n < 0:
            return None, "must not be negative"
        return (int(n) if n == int(n) else round(n, 4)), None
    if kind == "rate":
        s = str(v).strip()
        n = to_number(s[:-1]) / 100 if s.endswith("%") and to_number(s[:-1]) is not None else to_number(v)
        if n is None or not 0 <= n <= 1:
            return None, "must be a fraction between 0 and 1 (for example 0.03)"
        return round(n, 6), None
    if kind == "day":
        d = parse_due(v)
        return (d, None) if d else (None, "must be a day from 1 to 31")
    if kind == "date":
        j = jalali_of(v)
        return (j, None) if j else (None, "not a full date (use 1405-07-23 or 2026-10-14)")
    if kind == "hex":
        t = text_of(v).lstrip("#")
        return (t.upper(), None) if valid_hex(t) else (None, "not a 6-digit hex colour")
    if kind == "yesno":
        t = canon(v)
        if t in ("yes", "y", "true", "1"):
            return "Yes", None
        if t in ("no", "n", "false", "0"):
            return "No", None
        return None, "must be Yes or No"
    if kind == "type":
        t = ctx["types"].get(canon(v))
        return (t, None) if t else (None, f"unknown type (use {', '.join(ctx['types'].values())})")
    if kind == "cat":
        t = ctx["cats"].get(canon(v))
        if not t and ctx.get("lenient"):
            return text_of(v), None                          # e.g. restoring a backup with old names
        return (t, None) if t else (None, f"unknown category '{text_of(v)}'")
    if kind == "sub":
        t = ctx["subs"].get(canon(v))
        if not t and ctx.get("lenient"):
            return text_of(v), None
        return (t, None) if t else (None, f"unknown sub-category '{text_of(v)}'")
    return text_of(v), None


def knorm(kind, v, ctx):
    """A comparable form of a key cell."""
    if blank(v):
        return ""
    val, err = coerce(kind, v, ctx)
    if err or val is None:
        val = text_of(v)
    if isinstance(val, (int, float)):
        return round(float(val), 4)
    return canon(norm(val))


def same(kind, old, new, ctx):
    """Is the sheet's current value already the new value?"""
    if blank(old):
        return False
    o, err = coerce(kind, old, ctx)
    o = text_of(old) if err or o is None else o
    if isinstance(new, (int, float)) and isinstance(o, (int, float)):
        return abs(float(o) - float(new)) < 0.005
    return str(o) == str(new)


def raw_equal(a, b):
    if blank(a) and blank(b):
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) < 0.005
    return text_of(a) == text_of(b)


# ----------------------------------------------------------------------------------------------
# The plan
# ----------------------------------------------------------------------------------------------
def default_keys(key, headers):
    return [h for h in SECTIONS[key]["key"] if h in headers]


def build_plan(table, upload, keys, ctx, lenient=False):
    """`lenient` lets categories and sub-categories that are not in the Categories sheet through
    (used to restore a backup that holds old names). It is off unless the person turns it on."""
    ctx = dict(ctx, lenient=bool(lenient))
    key = table["key"]
    kinds = SECTIONS[key]["kinds"]
    use_pos = POSITION in keys
    kcols = [k for k in keys if k != POSITION]
    updatable = [h for h in table["headers"] if h not in kcols and h not in table["computed"]]
    for i, r in enumerate(table["rows"], 1):
        r["ord"] = i
    frows = upload["rows"]
    for i, r in enumerate(frows, 1):
        r["ord"] = i

    def kv(r):
        return tuple(knorm(kinds.get(h, "text"), r["vals"].get(h), ctx) for h in kcols) + \
            ((r["ord"],) if use_pos else ())

    def label(r):
        bits = [text_of(r["vals"].get(h)) for h in kcols if not blank(r["vals"].get(h))]
        return " | ".join(bits) if bits else f"row {r['ord']}"

    sgroups, fgroups = defaultdict(list), defaultdict(list)
    for r in table["rows"]:
        sgroups[kv(r)].append(r)
    for r in frows:
        fgroups[kv(r)].append(r)
    plan = {"keys": list(keys), "lenient": bool(lenient), "updatable": updatable, "file_rows": len(frows), "sheet_rows": len(table["rows"]),
            "unmatched": [], "ambiguous": [], "invalid": [], "changes": [], "cells": [], "unchanged": 0,
            "by_col": Counter(), "matched": 0}
    pairs = []
    for k, fr in fgroups.items():
        sr = sgroups.get(k, [])
        if not sr:
            plan["unmatched"] += [{"idx": r["idx"], "label": label(r)} for r in fr]
        elif len(sr) == len(fr):
            pairs += list(zip(sr, fr))                   # same count: the n-th of each, in order
        else:
            plan["ambiguous"].append({"label": label(fr[0]), "in_file": len(fr), "in_sheet": len(sr),
                                      "idx": [r["idx"] for r in fr]})
    plan["sheet_only"] = sum(1 for k, sr in sgroups.items() if k not in fgroups for _ in sr)
    pairs.sort(key=lambda p: p[0]["row"])
    final_pairs = Counter()
    staged = []
    for srow, frow in pairs:
        plan["matched"] += 1
        new, bad = {}, None
        for h in updatable:
            fv = frow["vals"].get(h)
            if blank(fv):
                continue                                  # blank cells never erase data
            if raw_equal(fv, srow["vals"].get(h)):
                continue                                  # untouched: never judge values the file did not change
            val, err = coerce(kinds.get(h, "text"), fv, ctx)
            if err:
                bad = (h, fv, err)
                break
            new[h] = val
        if not bad and key == "transactions" and ("Category" in new or "Sub-category" in new):
            cat = new.get("Category") or srow["vals"].get("Category")
            sub = new.get("Sub-category") or srow["vals"].get("Sub-category")
            hit = ctx["pairs"].get((canon(cat), canon(sub)))
            if hit:
                new["Category"], new["Sub-category"] = hit
            elif lenient:
                new["Category"], new["Sub-category"] = text_of(cat), text_of(sub)
            else:
                bad = ("Category", f"{cat} / {sub}", f"'{cat} / {sub}' is not in the Categories sheet")
        if not bad and key == "budget" and "Monthly Budget" in new:
            cat = new.get("Category") or srow["vals"].get("Category")
            new["Monthly Budget"] = abs(new["Monthly Budget"]) if cat == "Income" else -abs(new["Monthly Budget"])
        if bad:
            plan["invalid"].append({"idx": frow["idx"], "row": srow["row"], "label": label(frow),
                                    "header": bad[0], "value": text_of(bad[1]), "reason": bad[2]})
            continue
        changes = [(h, srow["vals"].get(h), v) for h, v in new.items()
                   if not same(kinds.get(h, "text"), srow["vals"].get(h), v, ctx)]
        if key == "categories":
            final_pairs[(canon(new.get("Category", srow["vals"].get("Category"))),
                         canon(new.get("Sub-category", srow["vals"].get("Sub-category"))))] += 1
        staged.append((srow, frow, changes))
    if key == "categories":
        matched_ids = {id(p[0]) for p in pairs}
        for r in table["rows"]:
            if id(r) not in matched_ids:
                final_pairs[(canon(r["vals"].get("Category")), canon(r["vals"].get("Sub-category")))] += 1
    for srow, frow, changes in staged:
        if key == "categories" and any(h in ("Category", "Sub-category") for h, _, _ in changes):
            pair = tuple(canon(next((v for h, _, v in changes if h == n), srow["vals"].get(n)))
                         for n in ("Category", "Sub-category"))
            if final_pairs[pair] > 1:
                plan["invalid"].append({"idx": frow["idx"], "row": srow["row"], "label": label(frow),
                                        "header": "Category", "value": " / ".join(pair),
                                        "reason": "would create a duplicate category and sub-category"})
                continue
        if not changes:
            plan["unchanged"] += 1
            continue
        plan["changes"].append({"row": srow["row"], "label": label(frow), "changes": changes, "idx": frow["idx"]})
        for h, old, new in changes:
            plan["cells"].append({"row": srow["row"], "col": table["colno"][h], "header": h,
                                  "old": old, "new": new, "kind": kinds.get(h, "text")})
            plan["by_col"][h] += 1
        if srow["row"] in table["typed_rows"] and any(h in ("Category", "Sub-category") for h, _, _ in changes):
            # the typed Type would no longer follow the new category, so the formula comes back
            plan["cells"].append({"row": srow["row"], "col": table["colno"]["Type"], "header": "Type",
                                  "old": srow["vals"].get("Type"), "new": "__TYPE_FORMULA__", "kind": "formula"})
            plan["by_col"]["Type (formula restored)"] += 1
    return plan


# ----------------------------------------------------------------------------------------------
# Writing and undoing
# ----------------------------------------------------------------------------------------------
def verify(sheet, table, plan):
    """Raises StaleError when a cell to be changed no longer holds what the preview saw."""
    fresh = read_table(sheet, table["key"])
    now = {r["row"]: r["vals"] for r in fresh["rows"]}
    for c in plan["cells"]:
        if c["kind"] == "formula":
            continue
        vals = now.get(c["row"])
        if vals is None or not raw_equal(vals.get(c["header"]), c["old"]):
            raise StaleError(f"Row {c['row']} ({c['header']}) was changed in the sheet after the preview.")
    return fresh


def apply_plan(sheet, table, plan):
    """Writes the planned cells. Returns the undo record. Raises StaleError if the sheet moved on."""
    sheet.guard()
    verify(sheet, table, plan)
    sid = sheet.ws(table["sheet"]).id
    tmpl = sheet._tx_formulas() if any(c["kind"] == "formula" for c in plan["cells"]) else None
    reqs, undo = [], []
    for c in plan["cells"]:
        new = c["new"]
        if c["kind"] == "formula":
            new = shift_formula(tmpl[2], tmpl[0], c["row"])
            reqs.append(rq_values(sid, c["row"], c["col"], [new]))
        elif c["kind"] == "hex":
            reqs.append(rq_color_cell(sid, c["row"], c["col"], new, new))     # text and cell fill together
        else:
            reqs.append(rq_values(sid, c["row"], c["col"], [S(new) if isinstance(new, str) else new]))
        undo.append({"row": c["row"], "col": c["col"], "header": c["header"], "kind": c["kind"],
                     "old": None if blank(c["old"]) else c["old"], "new": new})
    def record(cells):
        return {"section": table["key"], "label": SECTIONS[table["key"]]["label"], "sheet": table["sheet"],
                "when": datetime.now().strftime("%Y-%m-%d %H:%M"), "rows": len({c["row"] for c in cells}),
                "cells": cells if len(cells) <= UNDO_MAX_CELLS else None}

    for i in range(0, len(reqs), CHUNK):
        try:
            sheet.batch(reqs[i:i + CHUNK])
        except Exception as e:                           # earlier chunks are already in the sheet
            raise PartialError(record(undo[:i]), i, len(reqs), e)
    return record(undo)


def undo_apply(sheet, rec):
    """Puts back every cell that still holds what the bulk update wrote. Returns (restored, skipped)."""
    sheet.guard()
    table = read_table(sheet, rec["section"])
    now = {r["row"]: r["vals"] for r in table["rows"]}
    sid = sheet.ws(rec["sheet"]).id
    formulas = {}
    if any(c["kind"] == "formula" for c in rec["cells"]):
        first = table["first_row"]
        t = L(table["colno"]["Type"])
        formulas = {first + i: str(r[0]) for i, r in enumerate(pad(sheet.get(rec["sheet"], f"{t}{first}:{t}", formulas=True), 1))}
    reqs, restored, skipped = [], 0, 0
    for c in rec["cells"]:
        if c["kind"] == "formula":
            ok = formulas.get(c["row"], "").startswith("=")
        else:
            vals = now.get(c["row"])
            ok = vals is not None and raw_equal(vals.get(c["header"]), c["new"])
        if not ok:
            skipped += 1
            continue
        old = c["old"]
        if c["kind"] == "hex" and old is not None:
            reqs.append(rq_color_cell(sid, c["row"], c["col"], old, old))
        else:
            reqs.append(rq_values(sid, c["row"], c["col"], [S(old) if isinstance(old, str) else old]))
        restored += 1
    for i in range(0, len(reqs), CHUNK):
        sheet.batch(reqs[i:i + CHUNK])
    return restored, skipped


# ----------------------------------------------------------------------------------------------
# Report (CSV text) and screens (Telegram HTML)
# ----------------------------------------------------------------------------------------------
def report_rows(plan):
    return [[csv_safe(c) for c in row] for row in _report_rows(plan)]


def _report_rows(plan):
    rows = [["Status", "Sheet row", "File row", "Row identified by", "Column", "Old value", "New value", "Note"]]
    for ch in plan["changes"]:
        for h, old, new in ch["changes"]:
            rows.append(["will change", ch["row"], ch["idx"], ch["label"], h, text_of(old) if not blank(old) else "", new, ""])
    for u in plan["unmatched"]:
        rows.append(["not in the sheet (skipped)", "", u["idx"], u["label"], "", "", "", "no row with this key"])
    for a in plan["ambiguous"]:
        rows.append(["ambiguous (skipped)", "", ";".join(map(str, a["idx"])), a["label"], "", "", "",
                     f"{a['in_file']} in the file but {a['in_sheet']} in the sheet; add another key column"])
    for i in plan["invalid"]:
        rows.append(["invalid (skipped)", i["row"], i["idx"], i["label"], i["header"], i["value"], "", i["reason"]])
    return rows


def short(v, n=26):
    s = "" if blank(v) else (money(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else text_of(v))
    return s if len(s) <= n else s[:n - 1] + "~"


def head(text):
    return f"<b><u>{esc(text)}</u></b>"


def diff(lines):
    return '<pre><code class="language-diff">' + esc("\n".join(lines)) + "</code></pre>"


def intro_html(table):
    sec = SECTIONS[table["key"]]
    shown = " | ".join(table["headers"])
    computed = [h for h in table["headers"] if h in table["computed"]]
    out = [head(f"Bulk update: {sec['label']}"),
           "1. Tap <b>Download current data</b> (or use your own file).\n"
           "2. Edit it in Excel. Do not change the header row.\n"
           "3. Send the .xlsx file here. A .txt or .csv file, or the rows pasted as a message, work too: "
           "the first line must be that same header row (columns separated by a tab, | or ;).\n"
           "   Text with no header row (plain sentences) is laid out by Gemini, then checked and previewed the same way.",
           f"<b>The header row must read exactly:</b>\n<pre>{esc(shown)}</pre>"]
    notes = ["Rows are found by columns you choose in the next step; the other columns are updated.",
             "Blank cells in the file never erase anything."]
    if computed:
        notes.append(f"Formula columns ({', '.join(computed)}) are never written.")
    notes.append(NOTES[table["key"]])
    out.append("<blockquote>" + "\n".join(esc(n) for n in notes) + "</blockquote>")
    out.append(f"<i>{len(table['rows'])} rows in the sheet now.</i>")
    return "\n".join(out)


def keys_html(b):
    table, sec = b["table"], SECTIONS[b["key"]]
    keys = b["keys"]
    kcols = [k for k in keys if k != POSITION]
    updatable = [h for h in table["headers"] if h not in kcols and h not in table["computed"]]
    by = " + ".join(kcols + (["row position"] if POSITION in keys else [])) or "nothing selected"
    out = [head(f"Bulk update: {sec['label']}"),
           f"<i>{esc(b['filename'])}: {len(b['upload']['rows'])} rows</i>"
           + ("\n<i>Gemini laid your text out in these columns. Look at the preview closely; "
              "nothing is written until you apply.</i>" if b.get("ai") else ""),
           "Pick the columns that <b>identify a row</b> (green). I find each row of your file in the sheet "
           "by them, then update the other columns.",
           f"<blockquote>Rows matched by: <b>{esc(by)}</b>\nWill be updated: {esc(', '.join(updatable)) or '-'}\n"
           + (f"Never written (formulas): {esc(', '.join(h for h in table['headers'] if h in table['computed']))}"
              if table["computed"] else "") + "</blockquote>"]
    if b["key"] == "transactions":
        out.append("<i>Tip: if a day has two entries with the same description, add Amount to the key.</i>")
    out.append("<i>Unknown categories (names that are not in the Categories sheet) are refused unless you allow them; "
               "allow them only to restore a backup that contains old names.</i>")
    return "\n".join(out)


def preview_html(b):
    plan, sec = b["plan"], SECTIONS[b["key"]]
    by = " + ".join([k for k in plan["keys"] if k != POSITION] + (["row position"] if POSITION in plan["keys"] else []))
    cells = len(plan["cells"])
    rows = [("File rows", plan["file_rows"]), ("Matched", plan["matched"]),
            ("Rows to change", len(plan["changes"])), ("Cells to change", cells),
            ("Already correct", plan["unchanged"]), ("Not in the sheet", len(plan["unmatched"])),
            ("Ambiguous", len(plan["ambiguous"])), ("Invalid", len(plan["invalid"]))]
    lines = [f"{'+' if n == 'Cells to change' and v else ' '} {n:<17}{v:>8}" for n, v in rows]
    out = [head(f"Bulk update: {sec['label']}"), f"<blockquote>Matched by: <b>{esc(by)}</b></blockquote>", diff(lines)]
    if plan["by_col"]:
        out += ["<b>Changes by column</b>", diff([f"+ {h:<24}{n:>6}" for h, n in plan["by_col"].most_common()])]
    sample = []
    for ch in plan["changes"][:5]:
        sample.append(f"  row {ch['row']}  {short(ch['label'], 30)}")
        for h, old, new in ch["changes"][:3]:
            sample.append(f"- {h}: {short(old)}")
            sample.append(f"+ {h}: {short(new)}")
    if sample:
        out += ["<b>First changes</b>", diff(sample)]
    skipped = []
    if plan["unmatched"]:
        skipped.append(f"{len(plan['unmatched'])} file rows are not in the sheet (this tool never adds rows)")
    if plan["ambiguous"]:
        skipped.append(f"{len(plan['ambiguous'])} keys appear a different number of times in the file and "
                       "the sheet; add another key column such as Amount")
    if plan["invalid"]:
        i = plan["invalid"][0]
        skipped.append(f"{len(plan['invalid'])} rows have a value that is not allowed, for example row {i['row']}: "
                       f"{i['reason']}")
    if skipped:
        out.append("<blockquote>" + "\n".join(esc(s) for s in skipped) + "\n<i>Skipped rows are never written; "
                   "tap Report for the full list.</i></blockquote>")
    if plan.get("lenient"):
        out.append("<i>Unknown categories are allowed for this update, so the Type may stay empty for them.</i>")
    out.append("<i>Nothing has been written yet. A backup of the current data is sent before anything is changed.</i>"
               if cells else "<b>Nothing to change.</b> Try another key, or check that the file differs from the sheet.")
    return "\n".join(out)


def result_html(rec, plan):
    return "\n".join([head("Bulk update done"),
                      f"<blockquote>{esc(rec['label'])}: <b>{len(plan['cells'])}</b> cells in "
                      f"<b>{len(plan['changes'])}</b> rows updated.</blockquote>",
                      "<i>The backup file above holds the data as it was; you can undo this update below, "
                      "or send the backup to /bulk to restore it later.</i>"])
