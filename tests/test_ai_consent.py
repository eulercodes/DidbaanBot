"""Gemini is only used when an owner switched it on, and one daily cap covers all budgets."""
import pytest
from chat import expense, make, start_budget

from didbaan import ai, config, insights


@pytest.fixture
def gemini(monkeypatch):
    calls = []

    async def fake(kind, payload, names, **kw):
        calls.append(kind)
        return "Gemini says hello", ai.OK
    monkeypatch.setattr(config, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(insights, "generate", fake)
    from didbaan.engine import ai_screens
    ai_screens.INSIGHT_CACHE.clear()
    return calls


async def seeded(chat, n, name=None):
    c = chat.client(n, f"P{n}")
    await start_budget(c, name=name)
    await expense(c, "Food", "Groceries", "a", "100k")
    return c


async def test_ai_is_off_by_default_even_with_a_key(db, gemini):
    eng, chat = make(db)
    c = await seeded(chat, 1)
    await c.say("/insights all")
    assert gemini == [] and "Gemini says hello" not in c.screen
    await c.say("/insights")
    assert "AI helpers are off" in c.screen


async def test_owner_turns_ai_on_and_it_is_used(db, gemini):
    eng, chat = make(db)
    c = await seeded(chat, 1)
    await c.say("/budgets")
    await c.tap("Settings")
    await c.tap("AI helpers")
    assert "Turn on AI helpers?" in c.screen
    await c.tap("Turn on")
    await c.say("/insights all")
    assert gemini == ["all"] and "Gemini says hello" in c.screen


async def test_the_global_daily_cap_is_shared_by_all_budgets(db, gemini, monkeypatch):
    monkeypatch.setattr(config, "AI_GLOBAL_MAX_CALLS", 1)
    eng, chat = make(db)
    a, b = await seeded(chat, 1), await seeded(chat, 2)
    for c in (a, b):
        await c.say("/budgets")
        await c.tap("Settings")
        await c.tap("AI helpers")
        await c.tap("Turn on")
    await a.say("/insights all")
    await b.say("/insights all")
    assert gemini == ["all"]
    assert "Gemini says hello" in a.screen and "Gemini says hello" not in b.screen
    assert "limit" in b.screen.lower()


async def test_sms_without_consent_never_calls_gemini(db, monkeypatch):
    from didbaan import smsparse
    called = []

    async def boom(*a, **k):
        called.append(1)
        return [], ai.OK
    monkeypatch.setattr(config, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(smsparse, "parse", boom)
    eng, chat = make(db)
    c = chat.client(1)
    await start_budget(c)
    await c.say("Withdrawal 250,000 Rial from card 6037 at 12:05 balance 9,000,000")
    assert called == []
