"""Runs the step-by-step forms on top of flows.py: ask a step, take an answer, save at the end."""
from __future__ import annotations

import logging

from didbaan.engine import flows, screens
from didbaan.engine.flows import (
    FLOW_ROLE,
    LABEL,
    PICK_ONLY,
    FlowError,
    apply_pick,
    apply_text,
    commit_flow,
    go_back,
    is_auto,
    load_flow_data,
    options_for,
    prompt_html,
    skip_filled,
)
from didbaan.engine.ui import flow_markup
from didbaan.store import StoreError
from didbaan.util import date_error, esc

log = logging.getLogger("didbaan.flow")


async def ask(c):
    f = c.ud["flow"]
    while is_auto(f["steps"][f["i"]], f):
        step = f["steps"][f["i"]]
        apply_pick(step, f, options_for(step, f)[0][1])
        f["i"] += 1
    step = f["steps"][f["i"]]
    opts = options_for(step, f)
    if step in PICK_ONLY and not opts:
        c.ud.pop("flow", None)
        await screens.show_menu(c, "There is nothing to choose from here. Check your category list.")
        return
    f["opts"] = opts
    c.show(prompt_html(step, f), flow_markup(opts, f["i"] > 0))


async def begin(c, kind, preset=None):
    if kind not in flows.FLOWS:
        await screens.show_menu(c, "That button is no longer active.")
        return
    if not c.need(FLOW_ROLE[kind]):
        return
    try:
        f = await c.run(load_flow_data, c.store, kind, preset)
    except (FlowError, StoreError) as e:
        await screens.show_menu(c, esc(str(e)))
        return
    f["cal"] = c.ud.get("cal", "j")                 # which calendar short date forms mean
    c.ud["flow"] = f
    await ask(c)


async def finish(c):
    from didbaan.engine import ai_screens
    f = c.ud.pop("flow")
    if not c.need(FLOW_ROLE[f["kind"]]):             # the person's role may have changed since the form opened
        return
    try:
        msg = await c.run(commit_flow, c.store, f, c.uid, c.who, c.shared)
    except (FlowError, StoreError, ValueError) as e:
        msg = esc(f"Could not save: {e}")
    except Exception:
        log.exception("commit failed")
        msg = "Could not save. It was logged."
    c.eng.forget_status(c.ws["id"])
    c.show(msg)                                       # the panel becomes the receipt and stays in the chat
    c.detach()
    if await ai_screens.next_sms(c):                  # more bank messages waiting: open the next one
        return
    await screens.show_menu(c)


async def process(c, value, is_pick):
    f = c.ud["flow"]
    step = f["steps"][f["i"]]
    err = apply_pick(step, f, value) if is_pick else apply_text(step, f, value)
    if err == "__stay__":                             # the calendar switch: remember it and ask again
        c.ud["cal"] = f.get("cal", "j")
        await ask(c)
        return
    if err:
        err = date_error(f.get("cal", "j")) if err == "__date__" else err
        c.show(esc(err) + "\n\n" + prompt_html(step, f), flow_markup(f["opts"], f["i"] > 0))
        return
    if step == "confirm":
        await finish(c)
        return
    f["i"] += 1
    skip_filled(f)
    await ask(c)


def go_back_and_ask(c):
    go_back(c.ud["flow"])


__all__ = ["LABEL", "ask", "begin", "finish", "process", "go_back_and_ask"]
