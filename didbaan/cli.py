"""python -m didbaan <command>"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from didbaan import config


def setup_logging(verbose=False):
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        level=logging.DEBUG if verbose else logging.INFO)
    for noisy in ("httpx", "httpcore", "telegram.ext", "apscheduler", "alembic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def cmd_run(args):
    from didbaan.runtime import serve
    asyncio.run(serve())
    return 0


def cmd_db(args):
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    from didbaan.db import MIGRATIONS, Database
    db = Database()
    if args.action == "upgrade":
        db.upgrade()
        print("Database is up to date.")
    with db.engine.connect() as c:
        current = MigrationContext.configure(c).get_current_revision()
    from alembic.config import Config
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    print(f"backend: {db.backend}\nschema:  {current or 'empty'}\nlatest:  {head}")
    return 0 if current == head else 1


def cmd_console(args):
    from didbaan.adapters.console import run_console
    return asyncio.run(run_console(user=args.user, name=args.name))


def cmd_import(args):
    from didbaan.legacy_import import run_import
    return run_import(args)


def cmd_health(args):
    """Exit 0 when the database answers and the scheduler ticked recently (for Docker / monitoring)."""
    import time

    from didbaan.accounts import Accounts
    from didbaan.db import Database
    try:
        db = Database()
        if not db.ping():
            raise RuntimeError("no answer")
        beat = (Accounts(db).kv_get("health") or {}).get("beat")
    except Exception as e:
        print(f"unhealthy: database: {type(e).__name__}")
        return 1
    if beat is None:
        print("unhealthy: the scheduler has not ticked yet")
        return 1
    age = time.time() - float(beat)
    if age > args.max_age:
        print(f"unhealthy: the scheduler last ticked {age:.0f}s ago")
        return 1
    print(f"ok: database up, scheduler ticked {age:.0f}s ago")
    return 0


def cmd_doctor(args):
    from didbaan.db import Database
    problems = []
    print(f"Didbaan {config.VERSION}")
    print(f"database : {Database().backend} ({config.DATABASE_URL.split('@')[-1] if '@' in config.DATABASE_URL else config.DATABASE_URL})")
    try:
        db = Database()
        print("connect  : ok" if db.ping() else "connect  : FAILED")
    except Exception as e:
        problems.append(f"cannot connect to the database: {e}")
    print(f"telegram : {'token set' if config.TOKEN else 'off'}")
    print(f"bale     : {'token set' if config.BALE_TOKEN else 'off'} (experimental)")
    print(f"sign-up  : {config.SIGNUP_MODE}")
    print(f"gemini   : {'key set' if config.GEMINI_API_KEY else 'off (built-in rules only)'}")
    if not (config.TOKEN or config.BALE_TOKEN):
        problems.append("no chat app is configured (TELEGRAM_BOT_TOKEN / BALE_BOT_TOKEN)")
    if config.SIGNUP_MODE == "closed" and not (config.ALLOWED or config.ALLOWED_BALE):
        problems.append("SIGNUP_MODE=closed but ALLOWED_USER_IDS / ALLOWED_BALE_IDS are empty: nobody can sign up")
    for p in problems:
        print("PROBLEM  :", p)
    return 1 if problems else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="didbaan", description="Didbaan budget bot")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("run", help="run the bot (default)").set_defaults(fn=cmd_run)
    d = sub.add_parser("db", help="database schema")
    d.add_argument("action", choices=["upgrade", "status"], nargs="?", default="status")
    d.set_defaults(fn=cmd_db)
    c = sub.add_parser("console", help="talk to the bot in your terminal (no chat app needed)")
    c.add_argument("--user", default="1")
    c.add_argument("--name", default="You")
    c.set_defaults(fn=cmd_console)
    i = sub.add_parser("import-sheet", help="move an old Google Sheet / .xlsx into a budget")
    i.add_argument("--xlsx", help="an .xlsx download of the old sheet")
    i.add_argument("--google", metavar="SHEET_ID", help="read the live Google Sheet (needs the 'sheets' extra)")
    i.add_argument("--creds", default="credentials.json", help="service-account file for --google")
    i.add_argument("--owner", required=True, help="who owns the new budget: telegram:ID or bale:ID")
    i.add_argument("--name", default="My budget")
    i.add_argument("--kind", default="personal", choices=["personal", "couple", "family", "business"])
    i.add_argument("--currency", default="Toman")
    i.add_argument("--state", help="the old data/state.json (opening balance)")
    i.add_argument("--dry-run", action="store_true", help="read and count everything, write nothing")
    i.set_defaults(fn=cmd_import)
    sub.add_parser("doctor", help="check the configuration").set_defaults(fn=cmd_doctor)
    h = sub.add_parser("health", help="exit 0 if the bot is alive: database up and scheduler ticking (for Docker)")
    h.add_argument("--max-age", type=int, default=180, help="seconds since the last scheduler tick that still count as alive")
    h.set_defaults(fn=cmd_health)
    args = p.parse_args(argv)
    setup_logging(args.verbose)
    if not getattr(args, "fn", None):
        args.fn = cmd_run
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
