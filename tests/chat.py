"""Helpers that drive the bot through the in-memory chat like a person would."""
from __future__ import annotations

from didbaan.adapters.memory import MemoryChat
from didbaan.engine.core import Engine


def make(db, platform="telegram"):
    eng = Engine(db)
    return eng, MemoryChat(eng, platform)


async def start_budget(c, kind="Just me", name=None, currency="Toman"):
    await c.say("/start")
    await c.tap(kind)
    if name:
        await c.say(name)
    else:
        await c.tap("onb:name")
    await c.tap(currency)
    return c


async def add_entry(c, kind, cat, sub, desc, amount, date="Continue"):
    """kind: 'Add expense' or 'Add income'"""
    if not any(d == "act:expense" for _, d in c.buttons()):
        await c.say("/start")
    await c.tap(kind)
    await c.tap(cat)
    await c.tap(sub)
    await c.say(desc) if desc else await c.tap("Skip")
    await c.say(str(amount))
    await c.tap(date)
    await c.tap("Save")
    return c


async def expense(c, cat, sub, desc, amount):
    return await add_entry(c, "Add expense", cat, sub, desc, amount)


def texts(c):
    return "\n".join(m.text for m in c.bot_msgs)


async def drive(c, amount, text="note", limit=12):
    """Answer whatever a form asks until it is saved: amounts typed, dates continued, other questions by the first option."""
    for _ in range(limit):
        labels = [t for t, _ in c.buttons()]
        if "Save" in labels:
            await c.tap("Save")
            return c
        screen = c.screen.lower()
        if "enter the amount" in screen or "type the amount" in screen:
            await c.say(str(amount))
        elif any(t.startswith("Continue") for t in labels):
            await c.tap("Continue")
        else:
            pick = next((t for t in labels if t not in ("Back", "Cancel")), None)
            if pick is None:
                await c.say(text)
            else:
                await c.tap(pick)
    raise AssertionError("the form never reached Save: " + c.screen)
