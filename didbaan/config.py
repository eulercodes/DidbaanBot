"""Settings read from the environment / .env file (see .env.example and docs/CONFIGURATION.md)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

VERSION = "4.0.0"

# -- storage -----------------------------------------------------------------------------------------------
# SQLite file by default; PostgreSQL for several users: postgresql+psycopg://user:pass@host/dbname
DATA = Path(os.environ.get("DATA_DIR", "data"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip() or f"sqlite:///{(DATA / 'didbaan.db').as_posix()}"

# -- platforms (set the token of every platform you want to serve) -------------------------------------------
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")               # Telegram
BALE_TOKEN = os.environ.get("BALE_BOT_TOKEN", "")              # Bale (experimental)
BALE_API = os.environ.get("BALE_API_URL", "https://tapi.bale.ai").rstrip("/")

# -- who may sign up ---------------------------------------------------------------------------------------
# open: anybody who writes to the bot may start a budget; invite: only people holding an invite code to a shared
# budget (and the ids listed below); closed: only the ids in ALLOWED_USER_IDS (Telegram) and ALLOWED_BALE_IDS (Bale).
SIGNUP_MODE = os.environ.get("SIGNUP_MODE", "open").strip().lower()
if SIGNUP_MODE not in ("open", "invite", "closed"):
    SIGNUP_MODE = "open"
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_USER_IDS", "").split(",") if x.strip()}
ALLOWED_BALE = {int(x) for x in os.environ.get("ALLOWED_BALE_IDS", "").split(",") if x.strip()}
# Operators: may run /admin (usage numbers, no budget data). Telegram ids, comma separated.
ADMINS = {int(x) for x in os.environ.get("ADMIN_USER_IDS", "").split(",") if x.strip()}
MAX_WORKSPACES_PER_USER = int(os.environ.get("MAX_WORKSPACES_PER_USER", "5"))
RATE_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "60"))           # events per person; 0 = off
TZ = ZoneInfo(os.environ.get("TIMEZONE", "Asia/Tehran"))
REMINDER_HOUR = int(os.environ.get("REMINDER_HOUR", "9"))
NUDGE_HOUR = int(os.environ.get("NUDGE_HOUR", "21"))
# Weekly / monthly coaching messages (insights.py). Without a key, or when a budget's owner has not switched AI helpers
# on, the rule-based version is sent.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS", "gemini-3.5-flash,gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
INSIGHTS_HOUR = int(os.environ.get("INSIGHTS_HOUR", "19"))             # -1 switches the scheduled messages off
INSIGHTS_WEEKDAY = int(os.environ.get("INSIGHTS_WEEKDAY", "4"))        # Monday=0 ... Friday=4 ... Sunday=6
# How much Gemini may see. totals: category totals only. patterns: also patterns found locally and labels that
# repeat 3+ times (never one-off descriptions or names). full: also the entries themselves (descriptions, dates).
INSIGHTS_DETAIL = os.environ.get("INSIGHTS_DETAIL", "totals").strip().lower()
if INSIGHTS_DETAIL not in ("totals", "patterns", "full"):
    INSIGHTS_DETAIL = "totals"
INSIGHTS_LANGUAGE = os.environ.get("INSIGHTS_LANGUAGE", "English")
INSIGHTS_MAX_CALLS = int(os.environ.get("INSIGHTS_MAX_CALLS_PER_DAY", "6"))   # hard cap on Gemini requests
# Gemini is also used for small, cheap jobs: reading a bank SMS, structuring pasted text for /bulk, and the
# written part of /forecast. They get their own daily caps (so a busy day of SMS never uses up the reviews).
# A cheap model goes first; the prompts are tiny and ask for JSON only.
GEMINI_PARSE_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_PARSE_MODELS", "gemini-3.5-flash-lite,gemini-3.5-flash").split(",") if m.strip()]
SMS_MAX_CALLS = int(os.environ.get("SMS_MAX_CALLS_PER_DAY", "60"))
BULK_AI_MAX_CALLS = int(os.environ.get("BULK_AI_MAX_CALLS_PER_DAY", "10"))
FORECAST_MAX_CALLS = int(os.environ.get("FORECAST_MAX_CALLS_PER_DAY", "6"))
# Bank messages in Rial but the budget in Toman? Set 10. Amounts read from a message are divided by this.
SMS_AMOUNT_DIVISOR = float(os.environ.get("SMS_AMOUNT_DIVISOR", "1") or 1) or 1.0
# Length of the invisible ruler line that makes every message the same width (0 = off).
# Each person can tune their own value with /width.
MSG_WIDTH = int(os.environ.get("MESSAGE_WIDTH", "28"))
# What /forecast (no argument) shows: all (six charts in one picture, the most CPU) or one of
# month, months, cats, goals, weekday, debts (one chart, about half the CPU). The buttons still reach every chart.
FORECAST_DEFAULT = os.environ.get("FORECAST_DEFAULT", "all").strip().lower() or "all"

# Daily cap over ALL workspaces together, so many people cannot exhaust one Gemini key (0 = no global cap).
AI_GLOBAL_MAX_CALLS = int(os.environ.get("AI_GLOBAL_MAX_CALLS_PER_DAY", "400"))
