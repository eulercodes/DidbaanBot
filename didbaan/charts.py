"""Charts drawn with matplotlib from a sheet snapshot. Every function returns PNG bytes.

Memory: matplotlib costs ~30 MB just to import and much more while drawing, and Python never gives
that memory back. So the bot process never imports it. `single()` and `dashboard()` start a short-lived
child process (this same file, run as a script), hand it the snapshot as JSON and read the PNG back.
When the child exits, all of its memory goes back to the system.
"""
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

Figure = None       # set by _load_mpl(), which only ever runs inside the child process
AVAILABLE = importlib.util.find_spec("matplotlib") is not None      # checks without importing


def _load_mpl():
    """matplotlib.figure.Figure draws and saves PNGs without pyplot, which skips its backend set-up (less CPU, less memory)."""
    global Figure
    from matplotlib.figure import Figure as _Figure
    Figure = _Figure


from didbaan import config, reports
from didbaan.util import short_money

INK, MUTED, GRID, BG = "#1F2937", "#6B7280", "#E5E7EB", "#FFFFFF"
GOOD, WARN, BAD = "#1E9E8A", "#E08E45", "#C0392B"


def _style(ax, title):
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold", color=INK, pad=10)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.set_facecolor(BG)


def _empty(ax, title, msg="Nothing to show yet"):
    _style(ax, title)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.text(0.5, 0.5, msg, ha="center", va="center", color=MUTED, fontsize=10, transform=ax.transAxes)


def _color(h):
    return "#" + (h or "6B7280").lstrip("#")


MAX_PX = 1280       # Telegram shows a photo at most 1280 px wide, so more pixels only cost CPU and upload time


def _png(fig):
    buf = io.BytesIO()
    dpi = min(150, int(MAX_PX / fig.get_figwidth()))          # 7.5 in stays at 150 dpi, the 16 in composites use 80
    fig.savefig(buf, format="png", dpi=dpi, facecolor=BG,     # no tight-trimming: the shape stays fixed
                pil_kwargs={"compress_level": 3})
    return buf.getvalue()


# -- panels ----------------------------------------------------------------------------------
def draw_spending(ax, snap, month):
    title = f"Spending by category  {month}"
    s = reports.month_summary(snap, month)
    types, colors = reports.cat_types(snap), reports.cat_colors(snap)
    items = sorted(((c, v) for c, v in s["spent"].items() if v > 0 and types.get(c) == "Expense"),
                   key=lambda x: -x[1])
    if not items:
        return _empty(ax, title, "No expenses this month")
    ax.pie([v for _, v in items], colors=[_color(colors.get(c)) for c, _ in items], startangle=90,
           counterclock=False, wedgeprops={"width": 0.38, "edgecolor": BG, "linewidth": 2})
    total = sum(v for _, v in items)
    ax.text(0, 0.06, short_money(total), ha="center", va="center", fontsize=15, fontweight="bold", color=INK)
    ax.text(0, -0.16, "spent", ha="center", va="center", fontsize=8, color=MUTED)
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold", color=INK, pad=10)
    ax.legend([f"{c}  {v / total * 100:.0f}%" for c, v in items], loc="center left",
              bbox_to_anchor=(1.0, 0.5), frameon=False, fontsize=8, labelcolor=INK)


def draw_budget(ax, snap, month):
    title = f"Budget used  {month}"
    usage = [u for u in reports.month_summary(snap, month)["usage"]]
    colors = reports.cat_colors(snap)
    if not usage:
        return _empty(ax, title, "No budgets set")
    usage = usage[::-1]
    y = range(len(usage))
    ax.barh(y, [100] * len(usage), color=GRID, height=0.55)
    for i, u in zip(y, usage):
        pct = u["pct"] * 100
        col = BAD if (pct > 100 and u["type"] == "Expense") else _color(colors.get(u["cat"]))
        ax.barh(i, min(pct, 100), color=col, height=0.55)
        ax.text(102, i, f"{pct:.0f}%  {short_money(u['actual'])} / {short_money(u['budget'])}",
                va="center", fontsize=8, color=BAD if (pct > 100 and u["type"] == "Expense") else INK)
    ax.set_yticks(list(y))
    ax.set_yticklabels([u["cat"] for u in usage], fontsize=8, color=INK)
    ax.set_xlim(0, 100)
    ax.set_xticks([])
    _style(ax, title)
    ax.spines["bottom"].set_visible(False)


def draw_trend(ax, snap, month, n=6):
    title = f"Income vs expenses  last {n} months"
    months, inc, exp = reports.trend(snap, month, n)
    if not any(inc) and not any(exp):
        return _empty(ax, title)
    x = range(len(months))
    w = 0.38
    ax.bar([i - w / 2 for i in x], inc, w, color=GOOD, label="Income")
    ax.bar([i + w / 2 for i in x], exp, w, color=WARN, label="Expenses")
    ax.plot(list(x), [a - b for a, b in zip(inc, exp)], color=INK, marker="o", linewidth=1.5,
            markersize=4, label="Net")
    ax.set_xticks(list(x))
    ax.set_xticklabels([m[5:] + "\n" + m[:4] if i == 0 or m[5:] == "01" else m[5:]
                        for i, m in enumerate(months)], fontsize=8)
    ax.yaxis.set_major_formatter(lambda v, _: short_money(v))
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="upper left", ncol=3)
    _style(ax, title)


def draw_daily(ax, snap, month):
    title = f"Spending pace  {month}"
    cum = reports.daily_cumulative(snap, month)
    s = reports.month_summary(snap, month)
    cap = sum(u["budget"] for u in s["usage"] if u["type"] == "Expense")
    if not any(cum):
        return _empty(ax, title, "No expenses this month")
    days = list(range(1, len(cum) + 1))
    last = max((i for i, v in enumerate(cum) if i == 0 or v != cum[i - 1]), default=0) + 1
    ax.plot(days[:last], cum[:last], color=INK, linewidth=2, label="Spent so far")
    ax.fill_between(days[:last], cum[:last], color=INK, alpha=0.08)
    if cap:
        ax.plot([1, len(days)], [cap / len(days), cap], color=WARN, linestyle="--", linewidth=1.3,
                label="Budget pace")
    ax.yaxis.set_major_formatter(lambda v, _: short_money(v))
    ax.set_xlim(1, len(days))
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    ax.set_xlabel("day of month", fontsize=8, color=MUTED)
    _style(ax, title)


def draw_debts(ax, snap):
    title = "Debt payoff"
    debts = [d for d in snap["debts"] if d["original"] > 0]
    if not debts:
        return _empty(ax, title, "No debts")
    debts = debts[::-1]
    y = range(len(debts))
    ax.barh(y, [d["original"] for d in debts], color=GRID, height=0.55)
    ax.barh(y, [max(0, d["original"] - d["current"]) for d in debts], color=GOOD, height=0.55)
    for i, d in zip(y, debts):
        pct = (d["original"] - d["current"]) / d["original"] * 100
        label = "paid off" if d["current"] <= 0 else f"{pct:.0f}%  left {short_money(d['current'])}"
        ax.text(d["original"] * 1.01, i, label, va="center", fontsize=8, color=INK)
    ax.set_yticks(list(y))
    ax.set_yticklabels([d["name"] for d in debts], fontsize=8, color=INK)
    ax.set_xlim(0, max(d["original"] for d in debts) * 1.35)
    ax.set_xticks([])
    _style(ax, title)
    ax.spines["bottom"].set_visible(False)


def draw_goals(ax, snap):
    title = "Savings goals"
    goals = [g for g in snap["goals"] if g["target"] > 0]
    if not goals:
        return _empty(ax, title, "No goals")
    goals = goals[::-1]
    y = range(len(goals))
    ax.barh(y, [100] * len(goals), color=GRID, height=0.55)
    for i, g in zip(y, goals):
        pct = g["current"] / g["target"] * 100
        ax.barh(i, min(pct, 100), color=GOOD, height=0.55)
        ax.text(102, i, f"{pct:.1f}%  {short_money(g['current'])} / {short_money(g['target'])}",
                va="center", fontsize=8, color=INK)
    ax.set_yticks(list(y))
    ax.set_yticklabels([g["name"] for g in goals], fontsize=8, color=INK)
    ax.set_xlim(0, 100)
    ax.set_xticks([])
    _style(ax, title)
    ax.spines["bottom"].set_visible(False)


PANELS = {
    "spending": lambda ax, snap, month: draw_spending(ax, snap, month),
    "budget": lambda ax, snap, month: draw_budget(ax, snap, month),
    "trend": lambda ax, snap, month: draw_trend(ax, snap, month),
    "pace": lambda ax, snap, month: draw_daily(ax, snap, month),
    "debts": lambda ax, snap, month: draw_debts(ax, snap),
    "goals": lambda ax, snap, month: draw_goals(ax, snap),
}


def _single(kind, snap, month):
    if Figure is None:
        _load_mpl()
    fig = Figure(figsize=(7.5, 4.6))
    ax = fig.subplots()
    PANELS[kind](ax, snap, month)
    fig.tight_layout()
    return _png(fig)


def _dashboard(snap, month):
    if Figure is None:
        _load_mpl()
    # Same wide shape (about 1.6 : 1) as the single charts, so every chart message is the same width.
    fig = Figure(figsize=(16, 9.8))
    axes = fig.subplots(3, 2)
    for ax, kind in zip(axes.flat, ["spending", "budget", "trend", "pace", "debts", "goals"]):
        PANELS[kind](ax, snap, month)
    fig.suptitle(f"Didbaan  {month}", x=0.02, ha="left", fontsize=16, fontweight="bold", color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.96), h_pad=2.5, w_pad=3)
    return _png(fig)


# -- forecast panels (they draw from the dict forecast.build() returns, nothing else) ----------------------
def draw_fc_month(ax, fc):
    me = (fc or {}).get("month_end")
    title = "Month-end forecast" + (f"  {me['month']}" if me else "")
    if not me or not me["actual"]:
        return _empty(ax, title, "No spending this month yet")
    d, days = me["day"], me["days"]
    xs = list(range(1, d + 1))
    px = list(range(d, days + 1))
    if me["avg_curve"]:
        ax.plot(range(1, len(me["avg_curve"]) + 1), me["avg_curve"], color=MUTED, linewidth=1.2, linestyle=":",
                label="Average of past months")
    ax.fill_between(px, me["low_curve"], me["high_curve"], color=WARN, alpha=0.15, linewidth=0)
    ax.plot(px, me["projection"], color=WARN, linewidth=2, linestyle="--", label="Forecast")
    ax.plot(xs, me["actual"], color=INK, linewidth=2.2, label="Spent so far")
    ax.fill_between(xs, me["actual"], color=INK, alpha=0.07)
    if me["budget"]:
        ax.axhline(me["budget"], color=BAD, linewidth=1.1, linestyle="--", label="Budget")
    ax.annotate(f"{short_money(me['end'])}", (days, me["projection"][-1]), xytext=(-4, 8), textcoords="offset points",
                ha="right", fontsize=9, fontweight="bold", color=WARN)
    ax.yaxis.set_major_formatter(lambda v, _: short_money(v))
    ax.set_xlim(1, days)
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.set_xlabel("day of month", fontsize=8, color=MUTED)
    _style(ax, title)


def draw_fc_months(ax, fc):
    title = "Outlook: this month and the next 3"
    nm = (fc or {}).get("months")
    if not nm:
        return _empty(ax, title, "Needs 3 full months of entries")
    hist, fut = nm["history"], nm["forecast"]
    labels = [h["month"] for h in hist] + [f["month"] for f in fut]
    n_h = len(hist)
    x = list(range(len(labels)))
    w = 0.38
    inc = [h["income"] for h in hist] + [f["income"] for f in fut]
    exp = [h["expense"] for h in hist] + [f["expense"] for f in fut]
    for i in x:
        solid = i < n_h
        ax.bar(i - w / 2, inc[i], w, color=GOOD, alpha=1 if solid else 0.45, hatch=None if solid else "//",
               edgecolor="white", label="Income" if i == 0 else None)
        ax.bar(i + w / 2, exp[i], w, color=WARN, alpha=1 if solid else 0.45, hatch=None if solid else "//",
               edgecolor="white", label="Expenses" if i == 0 else None)
    ax.errorbar([n_h + j + w / 2 for j in range(len(fut))], [f["expense"] for f in fut],
                yerr=[f["expense_band"] for f in fut], fmt="none", ecolor=INK, capsize=3, linewidth=1)
    ax.plot(x, [a - b for a, b in zip(inc, exp)], color=INK, marker="o", linewidth=1.5, markersize=4, label="Net")
    top = max(inc + [e + f["expense_band"] for e, f in zip(exp[n_h:], fut)] + exp) or 1
    ax.set_ylim(0, top * 1.22)
    ax.axvline(n_h - 0.5, color=MUTED, linewidth=1, linestyle=":")
    ax.text(n_h - 0.42, top * 1.2, "forecast (hatched)", fontsize=8, color=MUTED, va="top")
    ax.set_xticks(x)
    ax.set_xticklabels([m[5:] + "\n" + m[:4] if i == 0 or m[5:] == "01" else m[5:] for i, m in enumerate(labels)], fontsize=8)
    ax.yaxis.set_major_formatter(lambda v, _: short_money(v))
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="upper left", ncol=3)
    _style(ax, title)


def draw_fc_cats(ax, fc):
    title = "Next month by category vs budget"
    cats = (fc or {}).get("cats")
    if not cats:
        return _empty(ax, title, "Needs 3 full months of entries")
    cats = cats[::-1]
    y = list(range(len(cats)))
    top = max(max(c["forecast"], c["budget"]) for c in cats) or 1
    ax.barh(y, [c["forecast"] for c in cats], height=0.55,
            color=[BAD if c["over"] else _color(c["color"]) for c in cats])
    for i, c in zip(y, cats):
        if c["budget"]:
            ax.plot([c["budget"]] * 2, [i - 0.38, i + 0.38], color=INK, linewidth=2)
        tag = f"{short_money(c['forecast'])}" + (f" / {short_money(c['budget'])}" if c["budget"] else "") \
            + ("  rising" if c["rising"] else "")
        ax.text(max(c["forecast"], c["budget"]) + top * 0.02, i, tag, va="center", fontsize=8,
                color=BAD if c["over"] else INK)
    ax.set_yticks(y)
    ax.set_yticklabels([c["category"] for c in cats], fontsize=8, color=INK)
    mid = (len(cats) - 1) / 2
    ax.set_ylim(mid - max(len(cats), 4) / 2 - 0.2, mid + max(len(cats), 4) / 2 + 0.2)
    ax.set_xlim(0, top * 1.4)
    ax.set_xticks([])
    _style(ax, title)
    ax.spines["bottom"].set_visible(False)
    ax.text(1.0, 1.02, "| = budget", transform=ax.transAxes, ha="right", fontsize=8, color=MUTED)


def _months_bar(ax, title, rows, name, empty_msg, deadline=False):
    if not rows:
        return _empty(ax, title, empty_msg)
    rows = rows[::-1]
    y = list(range(len(rows)))
    top = max([min(60, r["months_needed"]) for r in rows if r["months_needed"]] +
              [r.get("months_to_deadline") or 0 for r in rows] + [1])
    for i, r in zip(y, rows):
        need = r["months_needed"]
        if need is None:
            ax.text(0.2, i, "no recent payments to project from", va="center", fontsize=8, color=MUTED)
            continue
        col = GOOD if need == 0 or r.get("on_track") in (True, None) else BAD
        ax.barh(i, min(need, 60), height=0.55, color=col)
        label = "done" if need == 0 else f"{need} mo" + (" +" if need >= 60 else "")
        ax.text(min(need, 60) + top * 0.02, i, label + (f"   deadline in {r['months_to_deadline']} mo"
                if deadline and r.get("months_to_deadline") is not None else ""), va="center", fontsize=8, color=INK)
        if deadline and r.get("months_to_deadline") is not None:
            ax.plot([r["months_to_deadline"]] * 2, [i - 0.38, i + 0.38], color=INK, linewidth=2)
    ax.set_yticks(y)
    ax.set_yticklabels([r["name"] for r in rows], fontsize=8, color=INK)
    mid = (len(rows) - 1) / 2                                # centred, and one or two bars stay slim
    ax.set_ylim(mid - max(len(rows), 4) / 2 - 0.2, mid + max(len(rows), 4) / 2 + 0.2)
    ax.set_xlim(0, top * 1.6)
    ax.set_xticks([])
    _style(ax, title)
    ax.spines["bottom"].set_visible(False)


def draw_fc_goals(ax, fc):
    _months_bar(ax, "Goals: months to finish at today's pace", (fc or {}).get("goals"), "name", "No goals", deadline=True)


def draw_fc_debts(ax, fc):
    _months_bar(ax, "Debts: months to pay off at today's pace", (fc or {}).get("debts"), "name", "No debts")


def draw_fc_weekday(ax, fc):
    title = "Average spend by weekday"
    wd = (fc or {}).get("weekday")
    if not wd:
        return _empty(ax, title, "Needs about 3 weeks of entries")
    avg = wd["avg"]
    mean = sum(avg) / len(avg)
    top = max(range(len(avg)), key=lambda i: avg[i])
    ax.bar(range(7), avg, color=[WARN if i == top else GRID for i in range(7)], width=0.62)
    ax.axhline(mean, color=MUTED, linewidth=1, linestyle="--")
    for i, v in enumerate(avg):
        ax.text(i, v, short_money(v), ha="center", va="bottom", fontsize=8, color=INK)
    ax.set_xticks(range(7))
    ax.set_xticklabels(wd["labels"], fontsize=8)
    ax.yaxis.set_major_formatter(lambda v, _: short_money(v))
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    _style(ax, title)


FC_PANELS = {"month": draw_fc_month, "months": draw_fc_months, "cats": draw_fc_cats, "goals": draw_fc_goals,
             "weekday": draw_fc_weekday, "debts": draw_fc_debts}
FC_ORDER = ["month", "months", "cats", "goals", "weekday", "debts"]


def _fc_single(kind, fc):
    if Figure is None:
        _load_mpl()
    fig = Figure(figsize=(7.5, 4.6))
    ax = fig.subplots()
    FC_PANELS[kind](ax, fc)
    fig.tight_layout()
    return _png(fig)


def _fc_all(fc):
    if Figure is None:
        _load_mpl()
    fig = Figure(figsize=(16, 9.8))
    axes = fig.subplots(3, 2)          # same shape as the dashboard
    for ax, kind in zip(axes.flat, FC_ORDER):
        FC_PANELS[kind](ax, fc)
    fig.suptitle(f"Forecast  {fc.get('month', '')}", x=0.02, ha="left", fontsize=16, fontweight="bold", color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.96), h_pad=2.5, w_pad=3)
    return _png(fig)


# -- running in a child process ----------------------------------------------------------------
_CACHE, _CACHE_MAX = {}, 4          # identical job -> identical picture, so repeat taps cost no CPU (4 images ~ 1 MB)
_CACHE_LOCK = threading.Lock()


def _child_env():
    root = str(Path(__file__).resolve().parent.parent)
    env = dict(os.environ, MPLBACKEND="Agg", MALLOC_ARENA_MAX="2",
               PYTHONPATH=root + os.pathsep + os.environ.get("PYTHONPATH", ""))
    cfg = Path(config.DATA) / "mplconfig"                    # keeps matplotlib's font cache between runs
    try:
        cfg.mkdir(parents=True, exist_ok=True)
        env.setdefault("MPLCONFIGDIR", str(cfg))
    except OSError:
        pass
    return env


def _run_child(job):
    raw = json.dumps(job, default=str, sort_keys=True).encode("utf-8")
    key = hashlib.sha1(raw).hexdigest()
    with _CACHE_LOCK:
        if key in _CACHE:
            png = _CACHE.pop(key)
            _CACHE[key] = png                                # most recently used goes last
            return png
    p = subprocess.run([sys.executable, "-m", "didbaan.charts"], input=raw, capture_output=True,
                       timeout=120, env=_child_env(), cwd=str(Path(__file__).resolve().parent.parent))
    if p.returncode != 0 or not p.stdout.startswith(b"\x89PNG"):
        raise RuntimeError("chart worker failed: " + p.stderr.decode("utf-8", "replace")[-500:])
    with _CACHE_LOCK:
        _CACHE[key] = p.stdout
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
    return p.stdout


def single(kind, snap, month):
    return _run_child({"kind": kind, "snap": snap, "month": month})


def forecast(kind, fc):
    """Forecast chart(s) from forecast.build()'s dict. kind: 'all' or one of FC_ORDER."""
    return _run_child({"kind": "fc_" + kind, "fc": fc})


def dashboard(snap, month):
    return _run_child({"kind": "all", "snap": snap, "month": month})


if __name__ == "__main__":          # the child: JSON job on stdin, PNG on stdout
    try:
        os.nice(10)                  # on a small CPU quota the bot itself keeps its share while a chart is drawn
    except (AttributeError, OSError):
        pass
    job = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if job["kind"].startswith("fc_"):
        k = job["kind"][3:]
        png = _fc_all(job["fc"]) if k == "all" else _fc_single(k, job["fc"])
    else:
        png = (_dashboard(job["snap"], job["month"]) if job["kind"] == "all"
               else _single(job["kind"], job["snap"], job["month"]))
    sys.stdout.buffer.write(png)
    sys.stdout.buffer.flush()
