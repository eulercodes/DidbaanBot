import asyncio
import json

import httpx

from didbaan import ai, config


def run(models, handler, **kw):
    config.GEMINI_API_KEY = "test-key"
    try:
        return asyncio.run(ai.ask("system", "user", models=models, transport=httpx.MockTransport(handler), **kw))
    finally:
        config.GEMINI_API_KEY = ""


def reply(text, finish="STOP"):
    return httpx.Response(200, json={"candidates": [{"finishReason": finish, "content": {"parts": [{"text": text}]}}]})


def test_no_key_means_no_call():
    assert asyncio.run(ai.ask("s", "u"))[1] == ai.NO_KEY


def test_missing_model_falls_through_to_the_next():
    def handler(req):
        return httpx.Response(404) if "gone" in req.url.path else reply("hello")
    assert run(["gone", "alive"], handler) == ("hello", ai.OK)


def test_cut_off_reply_is_retried_on_the_next_model():
    def handler(req):
        return reply("cut off ...", "MAX_TOKENS") if "m1" in req.url.path else reply("complete answer")
    assert run(["m1", "m2"], handler, no_thinking=False, thinking_budget=1024) == ("complete answer", ai.OK)


def test_thinking_is_capped_when_asked():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content)["generationConfig"])
        return reply("ok")
    run(["m"], handler, max_tokens=8000, no_thinking=False, thinking_budget=1024)
    assert seen[0]["thinkingConfig"] == {"thinkingBudget": 1024} and seen[0]["maxOutputTokens"] == 8000


def test_overloaded_model_reports_error_not_quota():
    assert run(["m"], lambda req: httpx.Response(503))[1] == ai.ERROR
