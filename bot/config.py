"""Settings read from the environment / .env file."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

VERSION = "3.0.0"

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
SHEET_ID = os.environ.get("SHEET_ID", "")
CREDS = os.environ.get("GOOGLE_CREDENTIALS_FILE", "service_account.json")
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_USER_IDS", "").split(",") if x.strip()}
TZ = ZoneInfo(os.environ.get("TIMEZONE", "Asia/Tehran"))
REMINDER_HOUR = int(os.environ.get("REMINDER_HOUR", "9"))
NUDGE_HOUR = int(os.environ.get("NUDGE_HOUR", "21"))
# Weekly / monthly coaching messages (insights.py). Without a key the rule-based version is sent.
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
# Bank messages in Rial but the sheet in Toman? Set 10. Amounts read from a message are divided by this.
SMS_AMOUNT_DIVISOR = float(os.environ.get("SMS_AMOUNT_DIVISOR", "1") or 1) or 1.0
DATA = Path(os.environ.get("DATA_DIR", "data"))
# Length of the invisible ruler line that makes every message the same width (0 = off).
# Each person can tune their own value with /width.
MSG_WIDTH = int(os.environ.get("MESSAGE_WIDTH", "28"))
# What /forecast (no argument) shows: all (six charts in one picture, the most CPU) or one of
# month, months, cats, goals, weekday, debts (one chart, about half the CPU). The buttons still reach every chart.
FORECAST_DEFAULT = os.environ.get("FORECAST_DEFAULT", "all").strip().lower() or "all"
