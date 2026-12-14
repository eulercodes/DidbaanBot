"""Draw README pictures of the bot's real answers, from an in-memory chat with made-up people:
    python scripts/make_chat_shots.py
Needs Pillow. The text is what the bot really sends; only the frame is drawn here."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="didbaan-shots-"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from didbaan.adapters import render  # noqa: E402
from didbaan.adapters.memory import MemoryChat  # noqa: E402
from didbaan.db import Database  # noqa: E402
from didbaan.engine.core import Engine  # noqa: E402

FONTS = ["/usr/share/fonts/opentype/inter/Inter-Regular.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
BOLD = ["/usr/share/fonts/opentype/inter/Inter-SemiBold.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
BG, BOT, ME, TXT, MUTED = "#0E1621", "#182533", "#2B5278", "#F5F7FA", "#8FA3B8"
BTN = {"danger": "#B3404A", "success": "#2F8F5B", "primary": "#2F6BDA", None: "#2C3E50"}
W = 640


def font(paths, size):
    for p in paths:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


F, FB, FS = font(FONTS, 21), font(BOLD, 21), font(FONTS, 18)


def wrap(text, width_px, f):
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            test = (line + " " + word).strip()
            if f.getlength(test) <= width_px or not line:
                line = test
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def bubble_height(m, maxw):
    lines = wrap(m["text"], maxw - 32, F)
    h = 24 + 28 * len(lines)
    if m.get("kb"):
        h += 12 + 46 * len(m["kb"])
    return h


def draw_chat(msgs, name, title):
    maxw = W - 120
    height = 90 + sum(bubble_height(m, maxw) + 14 for m in msgs) + 20
    im = Image.new("RGB", (W, height), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 64], fill="#17212B")
    d.text((24, 18), title, font=FB, fill=TXT)
    y = 82
    for m in msgs:
        h = bubble_height(m, maxw)
        lines = wrap(m["text"], maxw - 32, F)
        wmax = max(F.getlength(x) for x in lines) + 32
        if m["me"]:
            x0 = W - 20 - max(wmax, 80)
            d.rounded_rectangle([x0, y, W - 20, y + 24 + 28 * len(lines)], 18, fill=ME)
        else:
            x0 = 20
            wbub = max(wmax, W - 120 if m.get("kb") else wmax)
            d.rounded_rectangle([x0, y, x0 + wbub, y + h], 18, fill=BOT)
        ty = y + 12
        for i, ln in enumerate(lines):
            d.text((x0 + 16, ty), ln, font=FB if (i == 0 and not m["me"] and m.get("bold")) else F, fill=TXT)
            ty += 28
        if m.get("kb") and not m["me"]:
            ty += 8
            for row in m["kb"]:
                bw = (W - 120 - 32 - 8 * (len(row) - 1)) / len(row)
                bx = x0 + 16
                for b in row:
                    d.rounded_rectangle([bx, ty, bx + bw, ty + 38], 10, fill=BTN.get(b.style, BTN[None]))
                    label = b.text
                    tw = FS.getlength(label)
                    d.text((bx + (bw - tw) / 2, ty + 8), label, font=FS, fill="#FFFFFF")
                    bx += bw + 8
                ty += 46
        y += h + 14
    return im


def snap(client, n=1, skip_user=False):
    out = []
    for m in client.chat.msgs:
        if m.deleted:
            continue
        if m.kind == "user":
            out.append({"me": True, "text": render.plain(m.html)})
        elif m.kind == "bot":
            out.append({"me": False, "text": render.plain(m.html).replace("\u2800", "").strip(), "kb": m.kb, "bold": True})
    return out[-n:]


async def main():
    out = ROOT / "assets" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    db = Database(f"sqlite:///{tempfile.mkdtemp()}/shots.db")
    db.upgrade()
    chat = MemoryChat(Engine(db))
    ada, bita = chat.client(1, "Ada"), chat.client(2, "Bita")
    await ada.say("/start")
    onboarding = snap(ada, 2)
    await ada.tap("Couple")
    await ada.say("Our budget")
    await ada.tap("Toman")
    await ada.say("/budgets")
    await ada.tap("Invite someone")
    await ada.tap("Editor")
    invite = snap(ada, 1)
    code = ada.screen.split("Code: ")[1].split()[0]
    await bita.say(f"/join {code}")
    joined = snap(bita, 2)
    draw_chat(onboarding, "Ada", "Didbaan").save(out / "start.png", optimize=True)
    draw_chat(invite, "Ada", "Didbaan  (Ada, owner)").save(out / "invite.png", optimize=True)
    draw_chat(joined, "Bita", "Didbaan  (Bita)").save(out / "join.png", optimize=True)
    print("wrote", ", ".join(sorted(p.name for p in out.glob("*.png"))))
    db.dispose()


asyncio.run(main())
