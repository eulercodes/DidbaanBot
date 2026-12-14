"""Talk to the whole bot in a terminal: `python -m didbaan console`. A real adapter without a network, handy for trying
the bot, for demos, and for playing both sides of a shared budget (`:user 2` switches who is typing)."""
from __future__ import annotations

import asyncio
import sys

from didbaan.adapters import render
from didbaan.adapters.memory import MemoryChat
from didbaan.db import Database
from didbaan.engine.core import Engine

HELP = ("Type text or a /command. A number presses that button.\n"
        ":user N [name]  switch to another person   :file PATH  upload a file   :quit  leave")


def show(client, seen):
    for m in client.chat.msgs:
        if m.kind == "user" or m.deleted:
            continue
        if seen.get(m.id) == m.edits:
            continue
        seen[m.id] = m.edits
        print("\n" + "-" * 60)
        if m.kind == "photo":
            print("[picture]")
        if m.kind == "doc":
            print(f"[file {m.filename}, {len(m.data)} bytes]")
        print(render.plain(m.html))
        if m.kb:
            flat = [b for row in m.kb for b in row]
            print()
            for n, b in enumerate(flat, 1):
                print(f"  {n:>2}. {b.text}")
    print()


async def run_console(user="1", name="You"):
    db = Database()
    await asyncio.to_thread(db.upgrade)
    eng = Engine(db)
    chat = MemoryChat(eng, "telegram")
    people = {}
    seen: dict[str, dict] = {}
    cur = chat.client(user, name)
    people[user] = cur
    print(HELP)
    await cur.say("/start")
    show(cur, seen.setdefault(user, {}))
    while True:
        try:
            line = await asyncio.to_thread(sys.stdin.readline)
        except KeyboardInterrupt:
            break
        if not line:
            break
        line = line.strip()
        if line in (":quit", ":q"):
            break
        if line.startswith(":user"):
            parts = line.split(None, 2)
            uid = parts[1] if len(parts) > 1 else "2"
            cur = people.setdefault(uid, chat.client(uid, parts[2] if len(parts) > 2 else f"Person {uid}"))
            print(f"(now typing as {cur.name}, id {uid})")
            await cur.say("/start")
        elif line.startswith(":file"):
            path = line.split(None, 1)[1]
            with open(path, "rb") as f:
                await cur.upload(path.rsplit("/", 1)[-1], f.read())
        elif line.isdigit():
            flat = [b for row in (next((m.kb for m in reversed(cur.chat.msgs) if m.kind == "bot" and m.kb and not m.deleted), None) or []) for b in row]
            n = int(line)
            if 1 <= n <= len(flat):
                await cur.tap(flat[n - 1].data)
            else:
                print("no such button")
        elif line:
            await cur.say(line)
        show(cur, seen.setdefault(cur.user, {}))
    db.dispose()
    return 0
