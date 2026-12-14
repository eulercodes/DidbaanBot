"""One small Gemini client shared by every feature that uses it, plus the daily call counters.

Why one place: the SMS reader, the /bulk text reader, the forecast write-up and the coaching reviews all
need the same things: try a list of models in order, never hang, say *why* an answer is missing (no key,
daily cap reached, Google out of quota, ...) so the bot can tell the person instead of going quiet.

Nothing here knows about Telegram or the sheet. Counters live in the bot's state dict that is passed in.
"""
import json
import re
import time

from didbaan import config

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# reasons returned with every answer
OK, NO_KEY, CAP, QUOTA, ERROR, BLOCKED, BAD_JSON = "ok", "no_key", "cap", "quota", "error", "blocked", "bad_json"

CAPS = {
    "insights": lambda: config.INSIGHTS_MAX_CALLS,
    "sms": lambda: config.SMS_MAX_CALLS,
    "bulk": lambda: config.BULK_AI_MAX_CALLS,
    "forecast": lambda: config.FORECAST_MAX_CALLS,
}
NAMES = {"insights": "AI reviews", "sms": "bank-message reads", "bulk": "text reads for bulk update",
         "forecast": "AI forecast notes"}


# -- daily counters -------------------------------------------------------------------------------
def _usage(state, day):
    u = state.setdefault("ai", {})
    if u.get("day") != day:
        u.clear()
        u.update(day=day, n={})
    return u.setdefault("n", {})


def limit(feature):
    return max(0, CAPS[feature]())


def used(state, feature, day):
    return int(_usage(state, day).get(feature, 0))


def left(state, feature, day):
    return max(0, limit(feature) - used(state, feature, day))


def allowed(state, feature, day):
    """True while today's count for this feature is under its cap. Without a key nothing is allowed."""
    return bool(config.GEMINI_API_KEY) and left(state, feature, day) > 0


def take(state, feature, day):
    n = _usage(state, day)
    n[feature] = int(n.get(feature, 0)) + 1


def why_not(state, feature, day):
    """Reason code when `allowed` is False."""
    if not config.GEMINI_API_KEY:
        return NO_KEY
    return CAP if left(state, feature, day) <= 0 else OK


def cap_notice(feature, state, day):
    """The sentence shown when the daily cap is used up. Plain text (no HTML)."""
    return (f"The daily limit for {NAMES[feature]} is used up ({used(state, feature, day)} of {limit(feature)} today). "
            "It starts again after midnight.")


# -- the call -------------------------------------------------------------------------------------
def _loads(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"[\[{].*[\]}]", t, flags=re.S)        # tolerate a stray sentence around the JSON
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                return None
    return None


async def ask(system, user, *, models=None, json_mode=False, schema=None, max_tokens=800, temperature=0.2,
              no_thinking=True, thinking_budget=None, total_timeout=30.0, transport=None):
    """Returns (text_or_parsed, reason). With json_mode the first value is the parsed JSON.

    * each model is tried once, in order; 429 or an unknown model moves on to the next
    * `total_timeout` is for the whole call, so a slow Google can never leave the person waiting for minutes
    * reason is OK, NO_KEY, QUOTA (every model said 429), ERROR, BLOCKED (empty/blocked answer), BAD_JSON
    """
    import httpx
    if not config.GEMINI_API_KEY:
        return None, NO_KEY
    models = models or config.GEMINI_MODELS
    gen = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if json_mode:
        gen["responseMimeType"] = "application/json"
        if schema:
            gen["responseSchema"] = schema
    base = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}]}
    deadline = time.monotonic() + total_timeout
    saw_quota = saw_other = saw_blocked = False
    partial = None                                            # a reply that stopped at the token limit
    async with httpx.AsyncClient(timeout=httpx.Timeout(min(total_timeout, 25.0)), transport=transport) as client:
        for model in models:
            left_s = deadline - time.monotonic()
            if left_s < 2:
                saw_other = True
                break
            variants = [dict(gen)]
            if thinking_budget and not no_thinking:           # thinking tokens count against maxOutputTokens: cap them
                variants.insert(0, dict(gen, thinkingConfig={"thinkingBudget": thinking_budget}))
            if no_thinking:                                   # tiny jobs do not need to think; saves tokens and time
                variants.insert(0, dict(gen, thinkingConfig={"thinkingBudget": 0}))
            for g in variants:
                try:
                    r = await client.post(ENDPOINT.format(model=model), json=dict(base, generationConfig=g),
                                          headers={"x-goog-api-key": config.GEMINI_API_KEY,
                                                   "Content-Type": "application/json"},
                                          timeout=max(2.0, min(25.0, deadline - time.monotonic())))
                except httpx.HTTPError:
                    saw_other = True
                    break
                if r.status_code == 429:
                    saw_quota = True
                    break
                if r.status_code == 400 and "thinkingConfig" in g:
                    continue                                  # this model does not take that setting: retry without
                if r.status_code != 200:
                    saw_other = True
                    break
                try:
                    cand = r.json()["candidates"][0]
                    parts = cand["content"]["parts"]
                except (KeyError, IndexError, ValueError):
                    saw_blocked = True
                    break
                text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                if not text:
                    saw_blocked = True
                    break
                if not json_mode:
                    if cand.get("finishReason") == "MAX_TOKENS":   # cut off mid-answer: try the next model first
                        partial = partial or text
                        saw_other = True
                        break
                    return text, OK
                parsed = _loads(text)
                if parsed is None:
                    saw_blocked = True
                    break
                return parsed, OK
    if partial:
        return partial, OK
    if saw_quota and not (saw_other or saw_blocked):
        return None, QUOTA
    if saw_blocked and not saw_other and not saw_quota:
        return None, BLOCKED
    return None, QUOTA if saw_quota else ERROR
