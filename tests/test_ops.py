"""Health check, failure alerts, and the faster menu card."""
import random
import time
from argparse import Namespace

import pytest
from chat import expense, make, start_budget

from didbaan import cli, config, reports
from didbaan.engine import screens
from didbaan.engine.jobs import Scheduler
from didbaan.store import WorkspaceStore
from didbaan.util import fmt, set_timezone, today_j


def health(db, monkeypatch, max_age=180):
    monkeypatch.setattr("didbaan.db.Database", lambda *a, **k: db)
    return cli.cmd_health(Namespace(max_age=max_age))


async def test_health_needs_a_recent_scheduler_tick(db, monkeypatch, capsys):
    eng, chat = make(db)
    assert health(db, monkeypatch) == 1 and "has not ticked" in capsys.readouterr().out
    await Scheduler(eng, chat.deliver).tick()
    assert health(db, monkeypatch) == 0 and "ok" in capsys.readouterr().out
    eng.acc.kv_update("health", lambda v: {**v, "beat": time.time() - 999}, {})
    assert health(db, monkeypatch) == 1 and "last ticked" in capsys.readouterr().out
    assert health(db, monkeypatch, max_age=5000) == 0


async def test_a_failing_job_alerts_the_operator_once_and_leaks_no_data(db, monkeypatch):
    eng, chat = make(db)
    monkeypatch.setattr(config, "ADMINS", {1})
    admin = chat.client(1, "Admin")
    await start_budget(admin)
    await expense(admin, "Food", "Groceries", "SECRET-DESC", "10k")

    async def boom(self, w, now=None):
        raise ValueError("amount 12345 SECRET-DESC")
    monkeypatch.setattr(Scheduler, "_workspace_tick", boom)
    sched = Scheduler(eng, chat.deliver)
    await sched.tick()
    await sched.tick()
    alerts = [m for m in admin.bot_msgs if "Didbaan problem" in m.text]
    assert len(alerts) == 1 and "ValueError" in alerts[0].text
    assert "SECRET" not in alerts[0].text and "12345" not in alerts[0].text
    h = eng.acc.kv_get("health")
    assert h["failures"] == 2 and "ValueError" in h["last_error"]


async def test_admin_screen_shows_health(db, monkeypatch):
    eng, chat = make(db)
    monkeypatch.setattr(config, "ADMINS", {1})
    a = chat.client(1)
    await start_budget(a)
    await Scheduler(eng, chat.deliver).tick()
    await a.say("/admin")
    assert "Scheduler last ticked" in a.screen and "Job failures so far: 0" in a.screen
    other = chat.client(2)
    await start_budget(other)
    await other.say("/admin")
    assert "for the person who runs the bot" in other.screen


# -- the windowed snapshot behind the menu card -------------------------------------------------------------------------------------
def fill(acc, n=600, seed=3):
    set_timezone("Asia/Tehran")
    u, _ = acc.sign_up("telegram", 1, 1, "A")
    w = acc.create_workspace(u["id"], "Big")
    st = WorkspaceStore(acc.db, w["id"])
    rnd = random.Random(seed)
    cur = fmt(today_j())[:7]
    y, m = int(cur[:4]), int(cur[5:])
    for _ in range(n):
        back = rnd.randrange(0, 30)
        mm = m - back
        yy = y
        while mm < 1:
            mm += 12
            yy -= 1
        kind = rnd.choice([("Food", "Groceries", -1), ("Income", "Salary", 1), ("Housing", "Rent / Mortgage", -1)])
        st.add_entry(f"{yy:04d}-{mm:02d}-{rnd.randrange(1, 29):02d}", kind[0], kind[1], "", kind[2] * rnd.randrange(10, 900) * 1000, by=u["id"])
    return st


def test_windowed_snapshot_gives_the_same_month_numbers_and_balance(acc):
    st = fill(acc)
    st.set_opening(7_000_000)
    month = fmt(today_j())[:7]
    full, window = st.snapshot(light=True), st.snapshot(light=True, since=month)
    assert 0 < len(window["txs"]) < len(full["txs"]) and window["carry"] != 0
    a, b = reports.month_summary(full, month), reports.month_summary(window, month)
    assert a == b and a["balance"] is not None
    assert reports.safe_to_spend(full, today_j()) == reports.safe_to_spend(window, today_j())
    assert [t for t in full["txs"] if t["date"][:7] == month] == window["txs"]


def test_menu_card_is_identical_with_the_window(acc):
    st = fill(acc, n=200)
    st.set_opening(1_000_000)
    month = fmt(today_j())[:7]
    full_card = screens.views.status_html(today_j(), reports.month_summary(st.snapshot(light=True), month),
                                          reports.safe_to_spend(st.snapshot(light=True), today_j()), title="Big")
    assert screens.build_status(st, "Big") == full_card


def test_since_is_validated(acc):
    st = fill(acc, n=5)
    with pytest.raises(Exception):
        st.snapshot(since="1405-13")


