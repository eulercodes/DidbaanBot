"""Starts the database, the engine, every configured chat adapter and the scheduler, and keeps them running."""
from __future__ import annotations

import asyncio
import logging
import signal

from didbaan import config
from didbaan.adapters.base import PanelAdapter
from didbaan.db import Database
from didbaan.engine.core import Engine
from didbaan.engine.jobs import Scheduler

log = logging.getLogger("didbaan")


def build_adapters(engine: Engine) -> list[PanelAdapter]:
    out: list[PanelAdapter] = []
    if config.TOKEN:
        from didbaan.adapters.telegram import TelegramAdapter
        out.append(TelegramAdapter(engine, config.TOKEN))
    if config.BALE_TOKEN:
        from didbaan.adapters.bale import BaleAdapter
        out.append(BaleAdapter(engine, config.BALE_TOKEN))
    return out


async def serve(db: Database | None = None, adapters_factory=build_adapters, tick_seconds=60):
    db = db or Database()
    await asyncio.to_thread(db.upgrade)
    engine = Engine(db)
    adapters = adapters_factory(engine)
    if not adapters:
        raise SystemExit("No chat app is configured. Set TELEGRAM_BOT_TOKEN and/or BALE_BOT_TOKEN.")
    by_platform = {a.platform: a for a in adapters}

    async def deliver(identity, actions):
        a = by_platform.get(identity["platform"])
        if a is not None:
            await a.deliver(identity, actions)

    sched = Scheduler(engine, deliver)
    for a in adapters:
        await a.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:          # Windows
            pass
    log.info("Didbaan %s is running on: %s (database: %s)", config.VERSION, ", ".join(by_platform), db.backend)
    try:
        await asyncio.sleep(5)
        while not stop.is_set():
            try:
                await sched.tick()
            except Exception as e:
                log.exception("scheduler tick failed")
                await sched.failed("the scheduler", e)
            try:
                await asyncio.wait_for(stop.wait(), timeout=tick_seconds)
            except asyncio.TimeoutError:
                pass
    finally:
        for a in adapters:
            try:
                await a.stop()
            except Exception:
                log.exception("stopping %s failed", a.platform)
        db.dispose()
