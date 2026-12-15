"""Things the bot does on its own: bill and debt reminders, the evening nudge, scheduled reviews, the midnight refresh of
the live menu, the month roll-over, and messages for other people (somebody joined, a budget was deleted).

`Scheduler.tick()` is called once a minute by the runtime. Each budget is judged in ITS time zone, and what was done is
written into the budget's state, so a restart or a second process never sends something twice.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from didbaan import charts, config, reports, views
from didbaan.engine import ai_screens, screens, ui
from didbaan.engine.core import Ctx, Engine
from didbaan.engine.types import Action, Incoming, Photo, RefreshMenu, Send
from didbaan.store import WorkspaceStore
from didbaan.util import add_months, esc, fmt, money, next_occurrence_delta, occurrence, set_timezone, today_j

log = logging.getLogger("didbaan.jobs")


def when(delta):
    return "today" if delta == 0 else ("tomorrow" if delta == 1 else f"in {delta} days")


def build_reminders(store, today):
    msgs = []
    month = fmt(today)[:7]
    paid = store.debts_paid_in(month)
    for d in store.debts():
        if not d["due"] or d["current"] <= 0 or d["name"] in paid:
            continue
        delta = next_occurrence_delta(d["due"], today)
        if delta in (3, 1, 0):
            msgs.append(f"Debt payment due <b>{when(delta)}</b>: {esc(d['name'])} (day {d['due']}). "
                        f"Minimum {money(d['minpay'])}, balance {money(d['current'])}.")
    for b in store.bills():
        if not b["due"] or b["paid"]:
            continue
        delta = (occurrence(today.year, today.month, b["due"]) - today).days
        if delta in (3, 1, 0):
            msgs.append(f"Bill due <b>{when(delta)}</b>: {esc(b['name'])} (day {b['due']}), about {money(b['amount'])}.")
        elif delta < 0:
            msgs.append(f"Bill <b>overdue by {-delta} day(s)</b>: {esc(b['name'])} (due on day {b['due']}). "
                        "Mark it paid under Bills when done.")
    if today.weekday() == 6:                 # Friday: weekly budget check
        s = reports.month_summary(store.snapshot(light=True), month)
        for u in s["usage"]:
            if u["type"] == "Expense" and u["pct"] > 0.85:
                tag = "over budget" if u["pct"] > 1 else "near its limit"
                msgs.append(f"{esc(u['cat'])} is <b>{tag}</b>: {money(u['actual'])} of {money(u['budget'])} "
                            f"({u['pct'] * 100:.0f}%).")
    return msgs


class Scheduler:
    def __init__(self, engine: Engine, deliver):
        """`deliver(identity_dict, [actions])` is an async function the runtime provides."""
        self.eng = engine
        self.deliver = deliver

    # -- helpers --------------------------------------------------------------------------------------------------
    async def _ctx(self, ws_row, recipient):
        user, ident = recipient["user"], recipient["identity"]
        ws = dict(ws_row, role="owner")
        inc = Incoming(platform=ident["platform"], user=ident["external_id"], chat=ident["chat_id"], name=user["name"])
        return Ctx(self.eng, inc, user, ident, ws, {})

    async def _workspaces(self):
        from sqlalchemy import select

        from didbaan.models import Workspace

        def read():
            with self.eng.db.session() as s:
                return [{"id": w.id, "name": w.name, "kind": w.kind, "currency": w.currency, "timezone": w.timezone,
                         "state": dict(w.state or {})} for w in s.scalars(select(Workspace))]
        return await asyncio.to_thread(read)

    async def _claim(self, store, key, value):
        """Marks a job as done for `value` (a date); False when it already was. Mark first: a crash must not mean a
        double send."""
        got = []

        def mark(st):
            jobs = dict(st.get("jobs") or {})
            if jobs.get(key) == value:
                got.append(False)
                return
            jobs[key] = value
            st["jobs"] = jobs
            got.append(True)
        await asyncio.to_thread(store.update_state, mark)
        return got[0]

    # -- the tick -------------------------------------------------------------------------------------------------
    async def tick(self, now=None):
        await self.deliver_notices()
        for w in await self._workspaces():
            try:
                await self._workspace_tick(w, now)
            except Exception as e:
                log.exception("jobs for workspace %s failed", w["id"])
                await self.failed(f"jobs of budget #{w['id']}", e)
        await self.refresh_menus()
        await asyncio.to_thread(self.eng.acc.kv_update, "health", lambda v: {**v, "beat": time.time()}, {})

    async def failed(self, where, exc):
        """Count a failure and tell the operator (at most once an hour per place). Only the kind of error and where it
        happened are sent: never a message that could hold budget data. The details are in the log."""
        info = f"{type(exc).__name__} in {where}"

        def note(v):
            return {**v, "failures": int(v.get("failures", 0)) + 1, "last_error": info, "last_error_at": time.time()}
        try:
            await asyncio.to_thread(self.eng.acc.kv_update, "health", note, {})
            if not config.ADMINS:
                return
            if not await asyncio.to_thread(self.eng.acc.rate_hit, f"alert:{where}", 1, 3600):
                return
            for admin in config.ADMINS:
                ident = await asyncio.to_thread(self.eng.acc.find_identity, "telegram", str(admin))
                if ident:
                    await self._safe_deliver(ident, [Send(f"<b>Didbaan problem:</b> {esc(info)}. See the server log.")])
        except Exception:
            log.exception("could not record or report a failure")

    async def _workspace_tick(self, w, now=None):
        tz = ZoneInfo(w["timezone"]) if w["timezone"] else config.TZ
        local = (now.astimezone(tz) if now else datetime.now(tz))
        set_timezone(tz)
        today = today_j()
        store = WorkspaceStore(self.eng.db, w["id"])
        month = fmt(today)[:7]
        jobs = (w["state"].get("jobs") or {})
        # month roll-over: the "Paid?" flags of the bills start again
        last = w["state"].get("month")
        if last != month:
            def roll(st):
                st["month"] = month
            await asyncio.to_thread(store.update_state, roll)
            if last is not None:
                await asyncio.to_thread(store.reset_bills)
        hour = local.hour
        if hour >= config.REMINDER_HOUR and jobs.get("recurring") != fmt(today):      # any time later today if we were down
            if await self._claim(store, "recurring", fmt(today)):
                await self.recurring(w, store, today)
        if hour == config.REMINDER_HOUR and jobs.get("reminders") != fmt(today):
            if await self._claim(store, "reminders", fmt(today)):
                await self.reminders(w, store, today)
        if config.NUDGE_HOUR >= 0 and hour == config.NUDGE_HOUR and jobs.get("nudge") != fmt(today):
            if await self._claim(store, "nudge", fmt(today)):
                await self.nudge(w, store, today)
        if config.INSIGHTS_HOUR >= 0 and hour == config.INSIGHTS_HOUR:
            due = []
            if today.togregorian().weekday() == config.INSIGHTS_WEEKDAY and jobs.get("review_week") != fmt(today):
                due.append(("week", "review_week", fmt(today)))
            if today.day == 1 and jobs.get("review_month") != month:
                due.append(("month", "review_month", month))
            for kind, key, val in due:
                if await self._claim(store, key, val):
                    await self.review(w, store, kind)

    # -- the jobs ---------------------------------------------------------------------------------------------------
    async def reminders(self, w, store, today):
        recips = await asyncio.to_thread(self.eng.acc.recipients, w["id"], "reminders")
        if not recips:
            return
        msgs = await asyncio.to_thread(build_reminders, store, today)
        digest = None
        if today.day == 1:
            prev = add_months(fmt(today)[:7], -1)
            snap = await asyncio.to_thread(store.snapshot)
            caption = "<b>Last month in review</b>\n" + views.summary_html(reports.month_summary(snap, prev))
            png = None
            if charts.AVAILABLE:
                def render():
                    with self.eng.chart_lock:
                        return charts.dashboard(snap, prev)
                png = await asyncio.to_thread(render)
            digest = (caption, png, prev)
        for r in recips:
            actions: list[Action] = []
            if msgs:
                actions.append(Send(views.reminders_html(msgs), ui.markup([[("Open menu", "menu:new", "primary")]])))
            if digest:
                caption, png, prev = digest
                kb = screens.dash_markup(prev)
                actions.append(Photo(png, caption[:1000], kb) if png else Send(caption, kb))
            if actions:
                await self._safe_deliver(r["identity"], actions)

    async def recurring(self, w, store, today):
        """Recurring entries whose day has come: post the automatic ones, ask the editors about the others."""
        due = await asyncio.to_thread(store.due_recurring, today)
        if not due:
            return
        month = fmt(today)[:7]
        recips = await asyncio.to_thread(self.eng.acc.recipients, w["id"], "reminders")
        editors = [r for r in recips if await self._can_write(w, r)]
        state = await asyncio.to_thread(store.state)
        asked = dict(state.get("rc_asked") or {})
        for item in due:
            label = f"{money(item['amount'])}  {esc(item['desc'] or item['sub'])}  ({esc(item['cat'])} / {esc(item['sub'])})"
            if item["mode"] == "auto":
                res = await asyncio.to_thread(store.settle_recurring, item["row"], month, True, None, True)
                if res and not res["skipped"]:
                    self.eng.forget_status(w["id"])
                    sign = "+" if res["amount"] > 0 else "-"
                    for r in recips:
                        await self._safe_deliver(r["identity"], [Send(
                            f"<b>Posted automatically:</b> {sign}{label}\n<code>{res['date']}</code>. "
                            "Wrong? History deletes it; More > Recurring entries pauses it.")])
                continue
            due_day = occurrence(today.year, today.month, item["day"])
            late = (today - due_day).days
            if asked.get(str(item["row"])) == month and late not in (2, 5):
                continue                                         # already asked this month; repeat only after 2 and 5 days
            asked[str(item["row"])] = month
            kb = ui.markup([[("Post it", f"rc:post:{item['row']}", "success"), ("Skip this month", f"rc:skip:{item['row']}")]])
            for r in editors:
                await self._safe_deliver(r["identity"], [Send(
                    f"<b>Recurring entry due:</b> {label}\nDay {item['day']} of the month. Post it now?", kb)])
        await asyncio.to_thread(store.update_state, lambda st: st.__setitem__("rc_asked", asked))

    async def nudge(self, w, store, today):
        recips = await asyncio.to_thread(self.eng.acc.recipients, w["id"], "nudge")
        if not recips:
            return
        d = fmt(today)
        empty = await asyncio.to_thread(lambda: not any(t["date"] == d for t in store.tx_rows()))
        if not empty:
            return
        for r in recips:
            if r["user"]["id"] and await self._can_write(w, r):
                await self._safe_deliver(r["identity"], [Send(
                    "Nothing has been logged today. Anything to add?",
                    ui.markup([[("Add expense", "act:expense", "danger"), ("Add income", "act:income", "success")]]))])

    async def _can_write(self, w, r):
        role = await asyncio.to_thread(self.eng.acc.role_of, r["user"]["id"], w["id"])
        return role in ("editor", "owner")

    async def review(self, w, store, kind):
        recips = await asyncio.to_thread(self.eng.acc.recipients, w["id"], "insights")
        if not recips:
            return
        c = await self._ctx({k: w[k] for k in ("id", "name", "kind", "currency", "timezone")}, recips[0])
        try:
            text, _, status = await ai_screens.build_insight(c, kind, c.ws, store)
        except Exception:
            log.exception("scheduled %s review failed", kind)
            return
        if not text:
            return
        a = await ai_screens.load_ai(c)
        notice = ai_screens.ai_notice(a, "insights", status)
        body = (notice + "\n\n" if notice else "") + text
        for r in recips:
            await self._safe_deliver(r["identity"], [Send(body, ai_screens.insight_markup())])

    async def refresh_menus(self):
        """Rewrites each person's live menu card to today's date. The adapter edits the message it tracks."""
        def stale():
            from sqlalchemy import select

            from didbaan.models import Identity
            out = []
            with self.eng.db.session() as s:
                for i in s.scalars(select(Identity)):
                    m = (i.meta or {}).get("menu")
                    if m:
                        out.append((i.id, i.user_id, m.get("date")))
            return out
        rows = await asyncio.to_thread(stale)
        for ident_id, user_id, date_str in rows:
            try:
                ws = await asyncio.to_thread(self.eng.acc.current, user_id)
                if not ws:
                    continue
                set_timezone(ws["timezone"])
                if date_str == fmt(today_j()):
                    continue
                store = WorkspaceStore(self.eng.db, ws["id"])
                text = await asyncio.to_thread(screens.build_status, store, ws["name"])
                ident = await asyncio.to_thread(self._identity, ident_id)
                await self._safe_deliver(ident, [RefreshMenu(text, ui.menu_markup(ws["role"]))])
            except Exception:
                log.exception("menu refresh failed for identity %s", ident_id)

    def _identity(self, ident_id):
        from didbaan.models import Identity
        with self.eng.db.session() as s:
            return self.eng.acc._identity_dict(s.get(Identity, ident_id))

    async def deliver_notices(self):
        """Messages for people other than the one who acted (a new member, a deleted budget)."""
        pending, self.eng.notices = self.eng.notices, []
        for n in pending:
            recips = n["to"] if n.get("to") is not None else await asyncio.to_thread(self.eng.acc.recipients, n["ws"])
            for r in recips:
                if n["skip"] == r["user"]["id"]:
                    continue
                if n["owners"] and n["ws"] is not None and await asyncio.to_thread(self.eng.acc.role_of, r["user"]["id"], n["ws"]) != "owner":
                    continue
                await self._safe_deliver(r["identity"], [Send(n["text"])])

    async def _safe_deliver(self, identity, actions):
        try:
            await self.deliver(identity, actions)
        except Exception:
            log.warning("could not message %s on %s", identity.get("external_id"), identity.get("platform"))
