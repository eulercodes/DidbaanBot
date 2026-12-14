"""Insights, forecasts and bank-message reading.

All numbers are worked out here, in plain Python. Gemini (when the budget's owner switched AI on and the operator set a
key) only writes the words, from aggregates; see INSIGHT_PRIVACY for what each level may send. Counters are per budget,
and one daily cap spans all budgets, so a crowd cannot use up the operator's key.
"""
from __future__ import annotations

import json
import logging
import re
import time

from didbaan import ai, charts, config, forecast, insights, reports, smsparse, views
from didbaan.engine import flows, screens
from didbaan.engine.flowrun import ask
from didbaan.engine.ui import markup, strip_tags
from didbaan.util import esc, fmt, money, today_j, trunc, uniq

log = logging.getLogger("didbaan.ai")

INSIGHT_CACHE: dict = {}          # (workspace, kind, day, detail) -> (timestamp, html, written_by_ai, status)
FC_CACHE: dict = {}
INSIGHT_TITLE = {"week": "Weekly review", "month": "Monthly review", "all": "Full review"}
DETAIL_FOOTER = {
    "totals": "Written by Gemini from totals only. Descriptions and dates never leave the bot.",
    "patterns": "Written by Gemini from totals, patterns found on the bot and labels that repeat. One-off descriptions "
                "and names stay here.",
    "full": "Written by Gemini from your entries, including descriptions."}
INSIGHT_PRIVACY = {
    "totals": "<b>What Gemini sees: totals only.</b>\nCategory totals and percentages. Goals and debts go as G1, D1. "
              "No descriptions, no dates, no names.",
    "patterns": "<b>What Gemini sees: totals and patterns.</b>\nCategory totals, patterns the bot found itself (vague "
                "entries, repeated small purchases, income spikes, months below zero), and labels that appear 3 or more "
                "times, such as a shop or an item. One-off descriptions, names and exact dates stay on the bot.",
    "full": "<b>What Gemini sees: your entries.</b>\nThe entries of the period with date, category, description and "
            "amount, plus the patterns above. On a free key Google may use this to improve its products and people may "
            "read it, so descriptions containing other people's names are shared too."}
AI_OFF_LINE = ("AI helpers are off for this budget, so the built-in rules are used. An owner can switch them on under "
               "Budgets and sharing > Settings.")


def ai_day():
    return fmt(today_j())


# -- the AI gate: owner switch, per-budget counters, one global daily cap ------------------------------------------------
async def load_ai(c):
    if getattr(c, "_ai", None) is None:
        ws_state = await c.run(c.store.state)
        g = await c.run(c.acc.kv_get, f"ai:global:{ai_day()}", 0)
        c._ai = {"switch": bool(ws_state.get("ai_on")), "st": {"ai": dict(ws_state.get("ai") or {})},
                 "global": int(g or 0)}
    return c._ai


def ai_on(a):
    return bool(config.GEMINI_API_KEY) and a["switch"]


def global_ok(a):
    return not config.AI_GLOBAL_MAX_CALLS or a["global"] < config.AI_GLOBAL_MAX_CALLS


def ai_allowed(a, feature="insights"):
    return ai_on(a) and global_ok(a) and ai.allowed(a["st"], feature, ai_day())


async def ai_persist(c, used_before=None):
    """Save this budget's counters, and add the calls made since `used_before` to the global count."""
    a = c._ai
    snapshot = dict(a["st"]["ai"])
    await c.run(c.store.update_state, lambda s: s.__setitem__("ai", snapshot))
    if used_before is not None:
        grew = sum(int(v) for v in (a["st"]["ai"].get("n") or {}).values()) - used_before
        if grew > 0:
            a["global"] += grew
            day = ai_day()
            await c.run(c.acc.kv_update, f"ai:global:{day}", lambda v: int(v or 0) + grew, 0)


def ai_total(a):
    return sum(int(v) for v in (a["st"]["ai"].get("n") or {}).values()) if a["st"]["ai"].get("day") == ai_day() else 0


async def ai_take(c, feature):
    a = await load_ai(c)
    before = ai_total(a)
    ai.take(a["st"], feature, ai_day())
    await ai_persist(c, before)


def ai_left_line(a, feature):
    if not config.GEMINI_API_KEY:
        return "AI is off (no Gemini key): the built-in rules are used."
    if not a["switch"]:
        return AI_OFF_LINE
    n = ai.left(a["st"], feature, ai_day())
    return (f"AI left today: <b>{n} of {ai.limit(feature)}</b>" if n
            else f"<b>AI limit reached</b> ({ai.limit(feature)} of {ai.limit(feature)} used today). It resets after midnight.")


def ai_notice(a, feature, status):
    if status == ai.CAP:
        return (f"<b>The daily AI limit is reached</b> ({ai.used(a['st'], feature, ai_day())} of {ai.limit(feature)} used). "
                "This is the built-in version, made from the same numbers. AI is back after midnight.")
    if status == ai.QUOTA:
        return ("<b>Gemini is out of free quota right now</b> (Google's limit, not the bot's). "
                "This is the built-in version; try the AI one again later.")
    if status in (ai.ERROR, ai.BLOCKED, ai.BAD_JSON):
        return "<b>Gemini did not give a usable answer</b>, so this is the built-in version. Try again in a few minutes."
    return ""


def why_not(a, feature):
    if not config.GEMINI_API_KEY or not a["switch"]:
        return ai.NO_KEY
    if not global_ok(a):
        return ai.CAP
    return ai.why_not(a["st"], feature, ai_day())


# -- insights --------------------------------------------------------------------------------------------------------------
async def build_insight(c, kind, ws=None, store=None):
    """The review as (html, written_by_ai, status). html is None when there is nothing to talk about yet."""
    store = store or c.store
    ws = ws or c.ws
    a = await load_ai(c)
    today = today_j()
    detail = config.INSIGHTS_DETAIL
    key = (ws["id"], kind, fmt(today), detail)
    now = time.time()
    cached = INSIGHT_CACHE.get(key)
    if cached:
        age, by_ai, st = now - cached[0], cached[2], cached[3]
        if by_ai and (age < 3600 or not ai_allowed(a)):
            return cached[1], True, "cached"
        if not by_ai and ((st in (ai.CAP, ai.NO_KEY) and age < 3600) or age < 600):
            return cached[1], False, st
    snap = await c.run(store.snapshot)
    facts = insights.build_facts(snap, today, kind)
    if not facts["entries"]:
        return None, False, "ok"
    names = insights.alias_names(snap)
    text, status = None, ai.NO_KEY
    if ai_allowed(a):
        payload = insights.remote_view(facts, detail)
        if detail == "full":
            payload["transactions"] = insights.ledger(snap, today, kind)
        await ai_take(c, "insights")
        try:
            text, status = await insights.generate(kind, payload, names, models=config.GEMINI_MODELS,
                                                   language=config.INSIGHTS_LANGUAGE, detail=detail)
        except Exception:
            log.exception("Gemini request failed")
            status = ai.ERROR
    else:
        status = why_not(a, "insights")
    title = INSIGHT_TITLE[kind] + (f" {facts['period'][6:]}" if kind == "month" else "")
    body = text or insights.fallback_text(kind, facts, names)
    out = views.heading(title) + "\n" + body
    if text:
        out += "\n<i>" + DETAIL_FOOTER[detail] + "</i>"
    INSIGHT_CACHE[key] = (now, out, bool(text), status)
    return out, bool(text), status


def insight_markup():
    return markup([[("Weekly review", "ins:week"), ("Monthly review", "ins:month")],
                   [("All time", "ins:all"), ("Forecast", "act:forecast", "primary")],
                   [("Menu", "menu:new", "primary")]])


async def show_insights_panel(c):
    a = await load_ai(c)
    text = "\n".join([
        views.heading("Insights"),
        "<blockquote>Coaching from your own entries: what totals hide, such as vague entries, many small purchases, "
        "loans logged as spending, spending after income spikes and the gap between goals and saving.\n"
        "All numbers are worked out on the bot; Gemini only writes the advice, and only if AI is on.</blockquote>",
        ai_left_line(a, "insights"),
        "<i>Pick a review. A weekly and a monthly one also arrive on their own.</i>"])
    c.show(text, markup([[("Weekly review", "ins:week", "primary"), ("Monthly review", "ins:month", "primary")],
                         [("All time", "ins:all"), ("Forecast", "act:forecast")],
                         [("What Gemini sees", "ins:privacy")], [("Menu", "menu:new")]]))


async def send_insight(c, kind):
    c.show(views.heading(INSIGHT_TITLE[kind]) + "\n<i>Reading your entries and writing the review. "
           "This can take up to half a minute.</i>")
    try:
        text, _, status = await build_insight(c, kind)
    except Exception:
        log.exception("insight failed")
        c.show("I could not read your data just now. Please try again in a minute.", insight_markup())
        return
    a = await load_ai(c)
    if not text:
        text = "There is not enough data for this review yet. Log a few entries first."
    notice = ai_notice(a, "insights", status)
    c.show((notice + "\n\n" if notice else "") + text, insight_markup())


def show_insight_privacy(c):
    c.show(INSIGHT_PRIVACY[config.INSIGHTS_DETAIL], markup([[("Back", "act:insights"), ("Menu", "menu")]]))


# -- forecast ---------------------------------------------------------------------------------------------------------------
FC_SYSTEM = """You are a calm, practical money coach in a private budget bot. You get a JSON forecast that the app computed from the person's own entries (month-end projection, next months, categories against budget, weekday pattern, goals, debts).
Write {n} short observations about what is likely to happen and which behaviour could change it. Each: the expected outcome with its number from the JSON, the likely reason, and one small step with an amount.
Rules: use ONLY numbers that appear in the JSON, never add or invent figures; call goals and debts by name; if the data is thin say so in one line. No investment, tax or legal advice. Be kind, never scolding.
Write in {language}. Telegram HTML: only <b> and <i>. Plain dash for list items. At most 140 words."""


async def fc_markup(c):
    a = await load_ai(c)
    label = "AI note" + (f" ({ai.left(a['st'], 'forecast', ai_day())} left)" if ai_on(a) else "")
    return markup([
        [("Month end", "fc:month"), ("Next months", "fc:months")],
        [("Categories", "fc:cats"), ("Goals", "fc:goals")],
        [("Weekdays", "fc:weekday"), ("Debts", "fc:debts")],
        [("All charts", "fc:all"), (label, "fc:ai", "primary")],
        [("Insights", "act:insights"), ("Menu", "menu:new", "primary")]])


async def forecast_for(c):
    cache = c.eng.fc_cache.get(c.ws["id"])
    now = time.monotonic()
    if cache and now - cache[0] < 300:
        return cache[1]
    snap = await c.run(c.store.snapshot)
    fc = await c.run(forecast.build, snap, today_j())
    c.eng.fc_cache[c.ws["id"]] = (now, fc)
    return fc


async def send_forecast(c, kind="all", old_msg=None):
    c.typing("photo")
    try:
        fc = await forecast_for(c)
    except Exception:
        log.exception("forecast failed")
        c.send("I could not read your data just now. Please try again in a minute.")
        return
    caption = views.forecast_html(fc, kind)
    if old_msg is not None:
        c.strip(old_msg)
    kb = await fc_markup(c)
    if not (fc.get("month_end") or fc.get("months")) or not charts.AVAILABLE:
        c.send(caption, kb)
        return

    def render():
        with c.eng.chart_lock:
            return charts.forecast(kind, fc)
    c.photo(await c.run(render), caption, kb)


def fc_payload(fc):
    """What Gemini may see of the forecast: numbers and category, goal and debt names. No curves, no descriptions."""
    out = {k: v for k, v in fc.items() if k not in ("notes", "enough")}
    me = dict(out.get("month_end") or {})
    for k in ("actual", "projection", "low_curve", "high_curve", "avg_curve"):
        me.pop(k, None)
    out["month_end"] = me or None
    if out.get("cats"):
        out["cats"] = [{k: v for k, v in x.items() if k != "color"} for x in out["cats"]]
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


async def send_forecast_note(c, old_msg=None):
    try:
        fc = await forecast_for(c)
    except Exception:
        log.exception("forecast note failed")
        c.send("I could not read your data just now. Please try again in a minute.")
        return
    if old_msg is not None:
        c.strip(old_msg)
    a = await load_ai(c)
    day = ai_day()
    c.typing("typing")
    body, footer, status = None, "", ai.NO_KEY
    ckey = (c.ws["id"], day, json.dumps(fc.get("notes")))
    cached = FC_CACHE.get(ckey)
    if cached and cached[0] > time.time() - 3600:
        body, footer, status = cached[1], "<i>Written by Gemini from the forecast numbers only.</i>", ai.OK
    elif fc.get("enough") and ai_allowed(a, "forecast"):
        await ai_take(c, "forecast")
        system = FC_SYSTEM.format(n="3", language=config.INSIGHTS_LANGUAGE)
        text, status = await ai.ask(system, fc_payload(fc), models=config.GEMINI_MODELS, max_tokens=6000,
                                    temperature=0.4, no_thinking=False, thinking_budget=1024, total_timeout=40)
        if text and len(text) > 40:
            body = insights.clean(text, {})
            footer = "<i>Written by Gemini from the forecast numbers only.</i>"
            FC_CACHE[ckey] = (time.time(), body)
        else:
            status = status if status != ai.OK else ai.BLOCKED
    elif fc.get("enough"):
        status = why_not(a, "forecast")
    if not body:
        body = "\n".join("- " + esc(n) for n in fc.get("notes", [])) or \
            ("The forecast needs at least 3 full months of entries." if not fc.get("enough") else "Nothing stands out yet.")
        footer = "<i>Built-in notes.</i>"
    notice = ai_notice(a, "forecast", status) if fc.get("enough") else ""
    c.send((notice + "\n\n" if notice else "") + views.heading("Forecast notes") + "\n" + body + "\n" + footer,
           await fc_markup(c))


# -- bank SMS and notifications (see smsparse.py) --------------------------------------------------------------------------
def load_sms_context(store):
    return store.categories(), store.tx_rows()


def sms_reason_text(a, reason):
    if reason == ai.CAP:
        return ai.cap_notice("sms", a["st"], ai_day()) + " I read the amount myself; please check it."
    if reason == ai.QUOTA:
        return "Gemini is out of free quota right now. I read the amount myself; please check it."
    if reason in (ai.ERROR, ai.BLOCKED, ai.BAD_JSON):
        return "Gemini did not answer. I read the amount myself; please check it."
    return "I read the amount myself; please check it."


def sms_flow(item, cats, hist, cal):
    """A normal add-expense / add-income flow with everything the message told us already filled in."""
    kind = "income" if item["ttype"] == "Income" else "expense"
    f = {"kind": kind, "steps": list(flows.FLOWS[kind]), "i": 0, "ttype": item["ttype"], "cats": cats, "hist": hist,
         "cal": cal, "label": "From a bank message", "amount": item["amount"], "suggest": item["amount"],
         "date": item["date"], "date_greg": item["date_greg"], "notes": []}
    pre = {"amount", "date"}
    if item.get("desc"):
        f["desc"] = flows.S(item["desc"])
        f["default_desc"] = item["desc"]
        pre.add("desc")
    if item.get("cat") and any(x["cat"] == item["cat"] and x["sub"] == item["sub"] and x["type"] == item["ttype"]
                               for x in cats):
        f["category"], f["sub"] = item["cat"], item["sub"]
        pre |= {"category", "sub"}
    f["prefilled"] = pre
    if item["source"] == "local":
        f["notes"].append(item.get("why") or "I read the amount myself; please check it.")
    elif item.get("cat") is None:
        f["notes"].append("Gemini could not pick a category. Choose one below.")
    if item.get("dup"):
        f["notes"].append("Heads up: an entry with this date and amount is already saved.")
    flows.skip_filled(f)
    return f


async def start_sms_item(c, item):
    sc = c.ud.get("sms_ctx") or {}
    c.ud["flow"] = sms_flow(item, sc.get("cats", []), sc.get("hist"), c.ud.get("cal", "j"))
    await ask(c)


async def next_sms(c):
    """After a bank-message entry was saved: open the next one of the same batch. True when one was opened."""
    queue = c.ud.get("sms_queue") or []
    if not queue:
        c.ud.pop("sms_ctx", None)
        return False
    await start_sms_item(c, queue.pop(0))
    return True


def sms_batch_html(items):
    lines = []
    for it in items:
        sign = "+" if it["ttype"] == "Income" else "-"
        where = f"{it['cat']}/{it['sub']}" if it.get("cat") else "category?"
        lines.append(f"{sign} {money(it['amount']):>12}  {trunc(where, 22)}")
        lines.append(f"  {it['date']}  {trunc(it.get('desc') or '-', 26)}" + ("  (already saved?)" if it.get("dup") else ""))
    ready = [i for i in items if i.get("cat") and not i.get("dup")]
    out = [views.heading(f"{len(items)} transactions found"), views.diff_block(lines)]
    if len(ready) < len(items):
        out.append("<i>Entries without a category, or that look already saved, are not part of Save all. "
                   "Use Review one by one for them.</i>")
    return "\n".join(out)


def sms_batch_markup(items):
    ready = [i for i in items if i.get("cat") and not i.get("dup")]
    rows = []
    if ready:
        rows.append([(f"Save {len(ready)}" + (" (all)" if len(ready) == len(items) else ""), "sms:all", "success")])
    rows += [[("Review one by one", "sms:each", "primary")], [("Cancel", "sms:cancel", "danger")]]
    return markup(rows)


def commit_many(store, items, uid, who, shared):
    """Saves several bank-message entries in one go; returns one receipt. Each is its own undo step."""
    lines, alerts = [], []
    for it in items:
        f = {"kind": "income" if it["ttype"] == "Income" else "expense", "ttype": it["ttype"], "category": it["cat"],
             "sub": it["sub"], "desc": flows.S(it.get("desc") or ""), "amount": it["amount"], "date": it["date"]}
        msg = flows.commit_tx(store, f, uid, who, shared, source="sms")
        sign = "+" if it["ttype"] == "Income" else "-"
        lines.append(f"{sign} {money(it['amount']):>12}  {trunc(it['cat'] + '/' + it['sub'], 24)}")
        m = re.search(r"Heads up:</b> (.*)$", msg)
        if m:
            alerts.append(strip_tags(m.group(1)))
    out = [views.heading(f"Saved {len(items)} entries"), views.diff_block(lines)]
    out += [f"<b>Heads up:</b> {esc(x)}" for x in uniq(alerts)]
    out.append("<i>Each one can be taken back with /undo, newest first.</i>")
    return "\n".join(out)


async def handle_sms(c, text):
    """A plain message that looks like a bank SMS or notification: read it, then confirm with the usual buttons."""
    if not c.need("editor"):
        return
    c.typing("typing")
    cats, txs = await c.run(load_sms_context, c.store)
    a = await load_ai(c)
    day = ai_day()
    if ai_allowed(a, "sms"):
        before = ai_total(a)
        items, reason = await smsparse.parse(text, cats, txs, a["st"], day)
        await ai_persist(c, before)
    else:
        items, reason = smsparse.local_parse(text), why_not(a, "sms")
    c.delete_source()                           # the message holds card and balance details: do not keep it
    if not items:
        why = ("Gemini found no transaction in that message." if reason == "none"
               else sms_reason_text(a, reason).replace(" I read the amount myself; please check it.", ""))
        c.show("<b>I could not find a transaction in that message.</b>\n<i>" + esc(why) + "</i>\n"
               "Use the menu to add it by hand.", c.eng.kb_menu(c.role), new=True, menu=True)
        return
    why = sms_reason_text(a, reason) if reason not in (ai.OK, "none") else None
    for it in items:
        it["dup"] = smsparse.duplicate_of(it, txs) is not None
        if why and it["source"] == "local":
            it["why"] = why
    c.ud["sms_ctx"] = {"cats": cats, "hist": reports.history({"txs": txs})}
    c.detach()
    if len(items) == 1:
        c.ud["sms_queue"] = []
        await start_sms_item(c, items[0])
        return
    c.ud["sms_batch"] = items
    c.show(sms_batch_html(items), sms_batch_markup(items), new=True)


async def handle_sms_action(c, act):
    if not c.need("editor"):
        return
    items = c.ud.get("sms_batch")
    if not items:
        await screens.show_menu(c, "That list of bank messages is no longer active.")
        return
    if act == "cancel":
        for k in ("sms_batch", "sms_queue", "sms_ctx"):
            c.ud.pop(k, None)
        await screens.show_menu(c, "Cancelled.")
    elif act == "all":
        ready = [i for i in items if i.get("cat") and not i.get("dup")]
        c.ud.pop("sms_batch", None)
        left = [i for i in items if i not in ready]
        msg = await c.run(commit_many, c.store, ready, c.uid, c.who, c.shared)
        c.eng.forget_status(c.ws["id"])
        c.show(msg)
        c.detach()
        c.ud["sms_queue"] = left
        if not await next_sms(c):
            await screens.show_menu(c)
    elif act == "each":
        c.ud.pop("sms_batch", None)
        c.ud["sms_queue"] = list(items)
        await next_sms(c)


SMS_HELP = ("<b><u>Bank messages</u></b>\nPaste or forward a bank SMS or app notification here as a normal message. "
            "I read the amount, whether it was money in or out, the date and the payee, suggest a category from your "
            "own list, and ask you to confirm. Several messages pasted together become one list.\n"
            "<blockquote>The message is deleted from the chat after it is read, because it can hold card and balance "
            "details. If AI is on, card-number-like digits are hidden before anything is sent to Gemini.</blockquote>")
