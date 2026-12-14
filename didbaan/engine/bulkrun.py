"""/bulk: update a whole section of a budget from a file. Owners only, and reachable only by typing the command.

The upload and the plan live in memory (a file can be megabytes); the update itself is one database transaction, and
the record that undoes it is kept in the database.
"""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime

from didbaan import ai, bulk, config
from didbaan.engine import ai_screens, screens
from didbaan.engine.screens import csv_bytes
from didbaan.engine.ui import markup
from didbaan.store import StoreError
from didbaan.util import esc

log = logging.getLogger("didbaan.bulk")

BULK_INTRO = ("<b><u>Bulk update</u></b>\nUpdate a whole part of your budget from an Excel file.\n"
              "<blockquote>1. Pick the part\n2. Send an .xlsx, .txt or .csv file, or paste the rows, with the header row "
              "matching exactly\n3. Choose which columns identify a row\n4. Check the preview, then apply\n"
              "A backup of the current data is sent first, the update is all-or-nothing, and it can be undone."
              "</blockquote>\nWhich part do you want to update?")
BULK_TEXT_EXT = (".txt", ".csv", ".tsv")


def sections_markup():
    rows, row = [], []
    for k in bulk.ORDER:
        row.append((bulk.SECTIONS[k]["label"], f"bk:sec:{k}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    return markup(rows + ([row] if row else []) + [[("Cancel", "menu", "danger")]])


def keys_markup(b):
    t, keys = b["table"], b["keys"]
    items = []
    for i, h in enumerate(t["headers"]):
        on = h in keys
        items.append((("Key: " if on else "") + h + (" (computed)" if h in t["computed"] else ""), f"bk:t:{i}",
                      "success" if on else None))
    on = bulk.POSITION in keys
    items.append((("Key: " if on else "") + "Row position", "bk:rn", "success" if on else None))
    rows = [items[i:i + 2] for i in range(0, len(items), 2)]
    if b["key"] in ("transactions", "budget"):
        rows.append([("Unknown categories: " + ("allowed" if b.get("lenient") else "not allowed"), "bk:len",
                      "danger" if b.get("lenient") else None)])
    return markup(rows + [[("Continue", "bk:go", "primary"), ("Cancel", "menu", "danger")]])


def file_buttons():
    return markup([[("Download current data (xlsx)", "bk:export", "primary")],
                   [("Other section", "bk:sections"), ("Cancel", "menu", "danger")]])


async def cmd_bulk(c, args):
    if not c.need("owner"):
        return
    if args and args[0].lower() == "undo":
        await offer_undo(c)
        return
    c.vol["bulk"] = {"stage": "section"}
    c.show(BULK_INTRO, sections_markup())


async def show_keys(c):
    b = c.vol["bulk"]
    b["stage"] = "keys"
    c.show(bulk.keys_html(b), keys_markup(b))


async def make_plan(c):
    b = c.vol["bulk"]
    kcols = [k for k in b["keys"] if k != bulk.POSITION]
    if not b["keys"]:
        c.show("Pick at least one column that identifies a row.\n\n" + bulk.keys_html(b), keys_markup(b))
        return

    def work():
        table = bulk.read_table(c.store, b["key"])
        if table["headers"] != b["table"]["headers"]:
            raise StoreError("The columns changed while you were working. Please start again with /bulk.")
        return table, bulk.build_plan(table, b["upload"], b["keys"], bulk.build_ctx(c.store), b.get("lenient"))

    b["table"], b["plan"] = await c.run(work)
    if not [h for h in b["table"]["headers"] if h not in kcols and h not in b["table"]["computed"]]:
        c.show("Every column is a key or computed, so there is nothing left to update. Turn some keys off.\n\n"
               + bulk.keys_html(b), keys_markup(b))
        return
    b["stage"] = "preview"
    n = len(b["plan"]["cells"])
    rows = ([[(f"Apply {n} changes", "bk:apply", "success")]] if n else []) + \
        [[("Change key", "bk:keys"), ("Report (CSV)", "bk:report")], [("Cancel", "menu", "danger")]]
    c.show(bulk.preview_html(b), markup(rows))


async def handle(c, data):
    if not c.need("owner"):
        return
    parts = data.split(":")
    act = parts[1]
    if act == "undo":
        await offer_undo(c)
        return
    if act == "undo_yes":
        await do_undo(c)
        return
    b = c.vol.get("bulk")
    gone = "That bulk update is no longer active. Send /bulk to start again."
    if not b:
        await screens.show_menu(c, gone)
        return
    if act in ("t", "rn", "len", "keys", "go", "report", "apply") and "upload" not in b:
        await screens.show_menu(c, gone)
        return
    if act == "sections":
        b.clear()
        b["stage"] = "section"
        c.show(BULK_INTRO, sections_markup())
    elif act == "sec":
        key = parts[2]
        b.clear()
        b.update(stage="await_file", key=key, table=await c.run(bulk.read_table, c.store, key))
        c.show(bulk.intro_html(b["table"]), file_buttons())
    elif act == "export":
        table = await c.run(bulk.read_table, c.store, b["key"])
        c.document(await c.run(bulk.export_xlsx, table), f"didbaan_{b['key']}.xlsx",
                   "Current data. Edit it, keep the header row, and send it back here.")
    elif act == "t":
        h = b["table"]["headers"][int(parts[2])]
        b["keys"] = [k for k in b["keys"] if k != h] if h in b["keys"] else b["keys"] + [h]
        await show_keys(c)
    elif act == "rn":
        b["keys"] = [k for k in b["keys"] if k != bulk.POSITION] if bulk.POSITION in b["keys"] \
            else b["keys"] + [bulk.POSITION]
        await show_keys(c)
    elif act == "len":
        b["lenient"] = not b.get("lenient")
        await show_keys(c)
    elif act == "keys":
        await show_keys(c)
    elif act == "go":
        await make_plan(c)
    elif act == "report" and b.get("plan"):
        c.document(csv_bytes(bulk.report_rows(b["plan"])), f"didbaan_{b['key']}_report.csv",
                   "Every change, and every row that was skipped, with the reason.")
    elif act == "apply" and b.get("plan") and b.get("stage") == "preview":
        await apply(c)


async def apply(c):
    b = c.vol["bulk"]
    b["stage"] = "applying"                                   # ignore a second tap
    try:
        await c.run(bulk.verify, c.store, b["table"], b["plan"])
    except bulk.StaleError as e:
        c.vol.pop("bulk", None)
        await screens.show_menu(c, esc(f"Nothing was written. {e} Send /bulk to start again."))
        return
    stamp = datetime.now(config.TZ).strftime("%Y%m%d_%H%M")
    c.document(await c.run(bulk.export_xlsx, b["table"]), f"backup_{b['key']}_{stamp}.xlsx",
               f"Backup of {bulk.SECTIONS[b['key']]['label']} before the update.")
    try:
        rec = await c.run(bulk.apply_plan, c.store, b["table"], b["plan"])
    except bulk.StaleError as e:
        c.vol.pop("bulk", None)
        await screens.show_menu(c, esc(f"Nothing was written. {e} Send /bulk to start again."))
        return
    except Exception as e:
        log.exception("bulk apply failed")
        c.vol.pop("bulk", None)
        await screens.show_menu(c, esc(f"The update did not happen and nothing was changed: {e}"))
        return
    await c.run(c.acc.kv_update, f"bulk_undo:{c.ws['id']}", lambda _: rec if rec["cells"] else None)
    await c.run(c.acc.audit, c.ws["id"], c.uid, "bulk.apply", section=b["key"], cells=len(b["plan"]["cells"]))
    plan = b["plan"]
    c.vol.pop("bulk", None)
    c.eng.forget_status(c.ws["id"])
    c.show(bulk.result_html(rec, plan), markup([[("Undo this update", "bk:undo", "danger"), ("Menu", "menu")]]))


async def _last_record(c):
    rec = await c.run(c.acc.kv_get, f"bulk_undo:{c.ws['id']}")
    return rec if rec and rec.get("cells") else None


async def offer_undo(c):
    rec = await _last_record(c)
    if not rec:
        await screens.show_menu(c, "There is no bulk update to undo.")
        return
    c.show(f"<b><u>Undo the last bulk update?</u></b>\n<blockquote>{esc(rec['label'])}, {len(rec['cells'])} cells in "
           f"{rec['rows']} rows, {esc(rec['when'])}</blockquote>\n<i>Only cells that still hold what the update wrote "
           "are put back; anything changed since is left alone and counted.</i>",
           markup([[("Undo it", "bk:undo_yes", "danger"), ("Keep it", "menu")]]))


async def do_undo(c):
    rec = await _last_record(c)
    if not rec:
        await screens.show_menu(c, "There is no bulk update to undo.")
        return
    restored, skipped = await c.run(bulk.undo_apply, c.store, rec)
    await c.run(c.acc.kv_update, f"bulk_undo:{c.ws['id']}", lambda _: None)
    c.eng.forget_status(c.ws["id"])
    await screens.show_menu(c, f"Bulk update undone: {restored} cells restored"
                            + (f", {skipped} left alone because they changed since." if skipped else "."))


# -- files and pasted text -----------------------------------------------------------------------------------------------
async def accept(c, b, upload, label, ai_read=False):
    b.update(upload=upload, filename=label, keys=bulk.default_keys(b["key"], b["table"]["headers"]), ai=ai_read)
    await show_keys(c)


async def ai_rows(c, b, text):
    """Free text with no header row: let Gemini lay it out in the section's columns. The result still goes through the
    same checks and preview as an Excel file."""
    a = await ai_screens.load_ai(c)
    tail = " Add the header line shown above, or send an .xlsx file."
    if not config.GEMINI_API_KEY or not a["switch"]:
        raise bulk.UploadError("The text has no header row, and AI helpers are not on for this budget." + tail)
    if not ai_screens.ai_allowed(a, "bulk"):
        raise bulk.UploadError("The text has no header row, and " + ai.cap_notice("bulk", a["st"], ai_screens.ai_day()) + tail)
    if len(text) > bulk.AI_MAX_CHARS:
        raise bulk.UploadError(f"The text has no header row and is too long for Gemini to read "
                               f"({len(text):,} of {bulk.AI_MAX_CHARS:,} characters)." + tail)
    system = bulk.ai_system(b["key"], b["table"], await c.run(bulk.build_ctx, c.store))
    await ai_screens.ai_take(c, "bulk")
    data, reason = await ai.ask(system, text, models=config.GEMINI_PARSE_MODELS, json_mode=True, schema=bulk.AI_SCHEMA,
                                max_tokens=8000, temperature=0.0, total_timeout=60)
    if data is None:
        why = {ai.QUOTA: "Gemini is out of free quota right now.", ai.NO_KEY: "Gemini is not set up."}.get(
            reason, "Gemini did not give an answer I can use.")
        raise bulk.UploadError(why + tail)
    return bulk.rows_from_ai(data, b["key"], b["table"]["headers"])


async def from_text(c, b, text, label, delete=False):
    prompt = bulk.intro_html(b["table"])
    ai_read = False
    try:
        try:
            upload = await asyncio.to_thread(bulk.read_text, text, b["key"], b["table"]["headers"])
        except bulk.NoHeader as e:
            c.typing("typing")
            try:
                upload = await ai_rows(c, b, text)
            except bulk.UploadError as e2:
                raise bulk.UploadError(f"{e}\n\n{e2}")
            ai_read, label = True, label + " (read by Gemini)"
    except bulk.UploadError as e:
        c.show(f"<b>I cannot use that text.</b>\n<pre>{esc(str(e))}</pre>\n" + prompt, file_buttons())
        return
    except Exception:
        log.exception("bulk text failed")
        c.show("<b>I could not read that text.</b>\n\n" + prompt, file_buttons())
        return
    if delete:
        c.delete_source()
    await accept(c, b, upload, label, ai_read)


async def on_text(c, text):
    """Text while a bulk update is open. True when it was dealt with here."""
    b = c.vol.get("bulk")
    if not b:
        return False
    if not c.need("owner"):
        return True
    if b.get("stage") == "await_file":
        await from_text(c, b, text, "Pasted message", delete=True)
        return True
    if b.get("stage") in ("keys", "preview"):
        c.delete_source()
        c.show("<i>A bulk update is open. Use the buttons below, or tap Cancel.</i>\n\n"
               + (bulk.keys_html(b) if b["stage"] == "keys" else bulk.preview_html(b)),
               keys_markup(b) if b["stage"] == "keys" else markup([[("Change key", "bk:keys"), ("Cancel", "menu", "danger")]]))
        return True
    return False


async def on_file(c):
    f = c.inc.file
    b = c.vol.get("bulk")
    if not c.need("owner"):
        return
    if not b or b.get("stage") != "await_file":
        c.show("I only take files during a bulk update. Send /bulk and pick a section first.",
               markup([[("Menu", "menu")]]), new=True)
        return
    prompt = bulk.intro_html(b["table"])
    name = (f.name or "").lower()
    is_text = name.endswith(BULK_TEXT_EXT)
    if not (name.endswith(".xlsx") or is_text):
        c.show("<b>Please send an .xlsx file</b> (an Excel workbook), a .txt or .csv file, or paste the rows as a "
               "message.\n\n" + prompt, file_buttons())
        return
    if f.size and f.size > bulk.MAX_UPLOAD_BYTES:
        c.show("<b>That file is larger than 5 MB.</b>\n\n" + prompt, file_buttons())
        return
    try:
        data = await f.load()
    except Exception:
        log.exception("bulk download failed")
        c.show("<b>I could not download that file.</b>\n\n" + prompt, file_buttons())
        return
    if is_text:
        c.delete_source()
        await from_text(c, b, bulk.decode_text(data), f.name)
        return
    try:
        upload = await asyncio.to_thread(bulk.read_upload, data, b["key"], b["table"]["headers"])
    except bulk.UploadError as e:
        c.show(f"<b>I cannot use that file.</b>\n<pre>{esc(str(e))}</pre>\n" + prompt, file_buttons())
        return
    except Exception:
        log.exception("bulk upload failed")
        c.show("<b>I could not read that file.</b>\n\n" + prompt, file_buttons())
        return
    c.delete_source()
    await accept(c, b, upload, f.name)


__all__ = ["cmd_bulk", "handle", "on_text", "on_file", "io"]
