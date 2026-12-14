"""Pure helpers: digits, amounts, Jalali dates, colours, text formatting."""
import colorsys
import contextvars
import html
import math
import random
import re
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import jdatetime

from didbaan import config

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


class S(str):
    """Marks user text that must be written as a literal string, never as a formula."""


def norm(text):
    return str(text).translate(_DIGITS).strip()


def esc(text):
    return html.escape(str(text), quote=False)


RULER = "\u2800"        # Braille blank: invisible, but not whitespace, so Telegram keeps it


def fit(text, width):
    """Ends a message with an invisible line of `width` characters. A bubble is as wide as its longest
    line (up to the device maximum), so giving every message the same invisible line makes every
    bubble the same width. The timestamp sits on that last line, so it costs almost no height."""
    return f"{text}\n{RULER * width}" if width and width > 0 else text


def csv_safe(v):
    """Text that starts with = + - @ would run as a formula when a CSV is opened in Excel; a leading
    apostrophe turns it back into plain text. Numbers are left alone."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        try:
            float(v.replace(",", ""))                  # a plain number such as -150000 stays a number
            return v
        except ValueError:
            return "'" + v
    return v


def trunc(text, n):
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "~"


# -- parsing -----------------------------------------------------------------
def parse_amount(text, allow_zero=False):
    t = norm(text).lower()
    for ch in (",", "\u066c", "\u060c", " "):
        t = t.replace(ch, "")
    t = t.replace("\u066b", ".")
    mult = 1
    if t.endswith("k"):
        mult, t = 1_000, t[:-1]
    elif t.endswith("m"):
        mult, t = 1_000_000, t[:-1]
    try:
        v = round(float(t) * mult, 2)
    except ValueError:
        return None
    if v != v or v in (float("inf"), float("-inf")) or v < 0 or v > 1e13 or (v == 0 and not allow_zero):
        return None
    return int(v) if v == int(v) else v


def parse_amount0(text):
    return parse_amount(text, allow_zero=True)


def parse_rate(text):
    t = norm(text).replace("%", "").replace("\u066b", ".")
    try:
        v = float(t)
    except ValueError:
        return None
    return round(v / 100, 6) if 0 <= v <= 100 else None


def parse_day(text):
    t = re.sub(r"\D", "", norm(text))
    return int(t) if t and 1 <= int(t) <= 31 else None


def parse_name(text):
    t = text.strip()
    return S(t) if 0 < len(t) <= 60 else None


def parse_desc(text):
    t = text.strip()
    return S(t) if 0 < len(t) <= 150 else None


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def parse_due(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= int(v) <= 31:
        return int(v)
    digits = re.sub(r"\D", "", norm(v))
    return int(digits) if digits and 1 <= int(digits) <= 31 else None


def pad(rows, n):
    return [list(r) + [""] * (n - len(r)) for r in rows]


def uniq(seq):
    out = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out


def shift_formula(formula, template_row, new_row):
    """Re-point relative refs such as D4 to D<new_row>. Absolute refs ($D$4) are untouched."""
    pattern = rf"(?<![A-Za-z$!_])([A-Z]{{1,2}}){template_row}(?![\d(])"
    return re.sub(pattern, rf"\g<1>{new_row}", formula)


# -- Jalali dates ------------------------------------------------------------
_tz = contextvars.ContextVar("didbaan_tz", default=None)


def set_timezone(tz):
    """Make `today_j` / `greg_today` follow this workspace's time zone (a name or a ZoneInfo) in the current context."""
    if isinstance(tz, str):
        try:
            tz = ZoneInfo(tz)
        except Exception:
            tz = None
    return _tz.set(tz)


def current_tz():
    return _tz.get() or config.TZ


def today_j():
    return jdatetime.date.fromgregorian(date=datetime.now(current_tz()).date())


@lru_cache(maxsize=8192)
def g2j(d):
    """A Gregorian date as a Jalali 'yyyy-mm-dd' string."""
    return fmt(jdatetime.date.fromgregorian(date=d))


def j2g(text):
    """A Jalali 'yyyy-mm-dd' string as a Gregorian date. Raises ValueError for a day that does not exist."""
    y, m, d = (int(x) for x in str(text).split("-"))
    return jdatetime.date(y, m, d).togregorian()


def fmt(d):
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def month_days(y, m):
    if m <= 6:
        return 31
    if m <= 11:
        return 30
    return 30 if jdatetime.date(y, 1, 1).isleap() else 29


def greg_today():
    return datetime.now(current_tz()).date()


def _from_greg(y, m, d):
    jd = jdatetime.date.fromgregorian(date=date(y, m, d))     # date() rejects Feb 30 etc.
    return fmt(jd), f"{y:04d}-{m:02d}-{d:02d}"


def parse_date_info(text, mode="j"):
    """Reads a date typed by a person, overwriting parts of today's date. Priority: day, month, year.

        08            only the day of today's date
        06-08         the month and the day of today's date
        1403-12-21    a full date (a Gregorian year such as 2026-10-30 is detected automatically)

    `mode` says which calendar the short forms refer to: "j" Jalali (default) or "g" Gregorian.
    A leading g or j overrides it for that one entry ("g 10-30", "j8").
    Returns (jalali 'yyyy-mm-dd', gregorian 'yyyy-mm-dd' or None when the input was Jalali), or None."""
    t = norm(text).lower()
    m = re.match(r"^([gj])[\s:]*(.*)$", t)
    if m:
        mode, t = m.group(1), m.group(2)
    try:
        nums = [int(p) for p in re.split(r"[-/. ]+", t) if p]
        if any(n > 99999 for n in nums):                          # absurdly long numbers are not dates
            return None
        jt, gt = today_j(), greg_today()
        if len(nums) == 1:                                        # day only
            return (_from_greg(gt.year, gt.month, nums[0]) if mode == "g"
                    else (fmt(jdatetime.date(jt.year, jt.month, nums[0])), None))
        if len(nums) == 2:                                        # month and day
            return (_from_greg(gt.year, nums[0], nums[1]) if mode == "g"
                    else (fmt(jdatetime.date(jt.year, nums[0], nums[1])), None))
        if len(nums) == 3:                                        # full date
            a, b, c = nums
            if 1700 <= a <= 2300:                                 # Gregorian year-month-day
                return _from_greg(a, b, c)
            if 1700 <= c <= 2300:                                 # Gregorian day-month-year
                return _from_greg(c, b, a)
            if 1200 <= a <= 1699:                                 # Jalali year-month-day
                return fmt(jdatetime.date(a, b, c)), None
            if a < 100:                                           # two-digit year
                return (_from_greg(2000 + a, b, c) if mode == "g"
                        else (fmt(jdatetime.date(1400 + a, b, c)), None))
        return None
    except (ValueError, OverflowError):
        return None


def parse_date(text, mode="j"):
    info = parse_date_info(text, mode)
    return info[0] if info else None


def _examples(mode):
    if mode == "g":
        d, label = greg_today(), "Gregorian"
        full = d.isoformat()
    else:
        d, label = today_j(), "Jalali"
        full = fmt(d)
    return d, label, f"{d.day:02d}", f"{d.month:02d}-{d.day:02d}", full


def date_hint(mode="j"):
    """Date prompt text. Today's own numbers are the examples, so it is clear what each form changes."""
    j, g = fmt(today_j()), greg_today()
    d, label, day, md, full = _examples(mode)
    other = "j" if mode == "g" else "g"
    od = today_j() if mode == "g" else g
    return (f"Default date: <code>{j}</code> (Jalali) = <code>{g.isoformat()}</code> (Gregorian).\n"
            "Tap Continue to use it, or send numbers to overwrite it, day first:\n"
            f"<code>{day}</code> changes the day, <code>{md}</code> the month and day, "
            f"<code>{full}</code> the full date.\n"
            f"Short forms are read as {label}. For the other calendar start with {other} "
            f"(<code>{other} {od.month:02d}-{od.day:02d}</code>) or tap the calendar button. "
            "A full date in either calendar is always understood.")


def date_error(mode="j"):
    j, g = today_j(), greg_today()
    _, _, day, md, full = _examples(mode)
    tries = []
    for x in (day, md, full, fmt(j), g.isoformat()):
        if x not in tries:
            tries.append(x)
    return "I could not read that date. Try " + ", ".join(tries[:-1]) + " or " + tries[-1] + "."


def occurrence(y, m, d):
    """Date y-m-d, clamped to the month length (day 31 in a 30 day month, and so on)."""
    return jdatetime.date(y, m, min(d, month_days(y, m)))


def next_occurrence_delta(due_day, today):
    delta = (occurrence(today.year, today.month, due_day) - today).days
    if delta >= 0:
        return delta
    y, m = (today.year, today.month + 1) if today.month < 12 else (today.year + 1, 1)
    return (occurrence(y, m, due_day) - today).days


def add_months(month, k):
    y, m = int(month[:4]), int(month[5:7])
    idx = y * 12 + (m - 1) + k
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


# -- numbers and text --------------------------------------------------------
def money(x):
    x = float(x or 0)
    return f"{int(x):,}" if x == int(x) else f"{x:,.2f}"


def short_money(x):
    x = float(x or 0)
    a = abs(x)
    if a >= 1e9:
        return f"{x / 1e9:.1f}B"
    if a >= 1e6:
        return f"{x / 1e6:.1f}M"
    if a >= 1e3:
        return f"{x / 1e3:.0f}K"
    return f"{x:.0f}"


def bar(p, width=10):
    """Progress bar with eighth-block precision, for example 62% -> ██████▏░░░"""
    p = 0.0 if p != p else max(0.0, min(1.0, p))
    cells = p * width
    full = int(cells)
    eighths = int((cells - full) * 8)
    out = "\u2588" * full
    if eighths and full < width:
        out += "\u258f\u258e\u258d\u258c\u258b\u258a\u2589"[eighths - 1]
    return out + "\u2591" * (width - len(out))


# -- colours -----------------------------------------------------------------
def valid_hex(h):
    return bool(re.fullmatch(r"[0-9A-Fa-f]{6}", str(h).strip().lstrip("#")))


def hex_to_rgb(h):
    h = str(h).strip().lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "%02X%02X%02X" % tuple(max(0, min(255, round(v))) for v in rgb)


def _hls(h):
    r, g, b = [v / 255 for v in hex_to_rgb(h)]
    return colorsys.rgb_to_hls(r, g, b)


def _from_hls(h, l, s):
    return rgb_to_hex([v * 255 for v in colorsys.hls_to_rgb(h % 1.0, l, s)])


def color_dist(a, b):
    return math.dist(hex_to_rgb(a), hex_to_rgb(b))


def near_color(group, everything, seed=""):
    """A new colour close to `group` (same hue family) but clearly different from each member."""
    group = [g.upper() for g in group if valid_hex(g)]
    everything = {e.upper() for e in everything if valid_hex(e)}
    if not group:
        return distinct_color([], seed)
    rnd = random.Random(seed)
    hls = [_hls(g) for g in group]
    sx = sum(math.cos(2 * math.pi * h) for h, _, _ in hls)
    sy = sum(math.sin(2 * math.pi * h) for h, _, _ in hls)
    hue = (math.atan2(sy, sx) / (2 * math.pi)) % 1.0
    light = sum(l for _, l, _ in hls) / len(hls)
    sat = sum(s for _, _, s in hls) / len(hls)
    best = None
    for _ in range(500):
        cand = _from_hls(hue + rnd.uniform(-18, 18) / 360,
                         min(0.8, max(0.3, light + rnd.uniform(-0.10, 0.10))),
                         min(0.9, max(0.2, sat + rnd.uniform(-0.08, 0.08))))
        if cand in everything:
            continue
        near_group = min(color_dist(cand, g) for g in group)
        near_all = min(color_dist(cand, e) for e in everything) if everything else 99
        score = min(near_group, 55) + 0.3 * min(near_all, 55)
        if best is None or score > best[0]:
            best = (score, cand)
    return best[1] if best else group[0]


def distinct_color(existing, seed=""):
    """A palette-style colour whose hue is far from every existing category colour."""
    rnd = random.Random(seed)
    hues = []
    for e in existing:
        if valid_hex(e):
            h, l, s = _hls(e)
            if s > 0.15:
                hues.append(h)
    best = (-1, 0.0)
    for step in range(0, 360, 3):
        h = step / 360
        gap = min((min(abs(h - x), 1 - abs(h - x)) for x in hues), default=0.5)
        gap += rnd.uniform(0, 0.01)
        if gap > best[0]:
            best = (gap, h)
    return _from_hls(best[1], 0.52 + rnd.uniform(-0.04, 0.04), 0.45 + rnd.uniform(-0.05, 0.05))
