# Configuration

Everything is read from environment variables. For local runs put them in `.env` (copy `.env.example`); with systemd or
Docker pass them as `EnvironmentFile` / `env_file`. A missing optional variable uses the default shown.
`python -m didbaan doctor` prints what the bot understood.

## Chat apps (at least one token)

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from @BotFather. |
| `BALE_BOT_TOKEN` | Bot token from Bale's bot father. **Experimental**: written against Bale's Telegram-like Bot API and tested against a stand-in server, not against Bale itself. |
| `BALE_API_URL` | Default `https://tapi.bale.ai`. |

## Database

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | empty | Empty means a SQLite file `DATA_DIR/didbaan.db`. For PostgreSQL: `postgresql://user:password@host:5432/dbname` (`postgres://` works too). The schema is created and upgraded automatically at start. |
| `DATA_DIR` | `data` | Folder for the SQLite file and the chart font cache. Must be writable and backed up. |

SQLite is fine for a household or a small group (it runs in WAL mode). Use PostgreSQL when many people will sign up, or when you
want proper backups and monitoring.

## Who may sign up

| Variable | Default | Meaning |
|---|---|---|
| `SIGNUP_MODE` | `open` | `open`: anybody who writes to the bot can start a budget. `invite`: only people with an invite code to a shared budget, plus the ids below. `closed`: only the ids below. |
| `ALLOWED_USER_IDS` | empty | Telegram ids that may always sign up (`/whoami` shows an id). |
| `ALLOWED_BALE_IDS` | empty | The same for Bale. |
| `ADMIN_USER_IDS` | empty | Telegram ids that may use `/admin` (counts only). |
| `MAX_WORKSPACES_PER_USER` | `5` | Budgets one person may own. |
| `RATE_LIMIT_PER_MINUTE` | `60` | Messages one person may send per minute; more are ignored with one polite warning. `0` = no limit. |

## Time and reminders

| Variable | Default | Meaning |
|---|---|---|
| `TIMEZONE` | `Asia/Tehran` | Time zone given to new budgets. Every budget then uses its own zone for "today" and its reminders. |
| `REMINDER_HOUR` | `9` | Hour for the daily reminder (debts and bills due, Friday budget warning, last month's review on the 1st). |
| `NUDGE_HOUR` | `21` | Evening nudge if nothing was logged today (editors and owners only). `-1` turns it off. |
| `INSIGHTS_HOUR` | `19` | Hour of the scheduled coaching messages. `-1` turns them off (`/insights` still works). |
| `INSIGHTS_WEEKDAY` | `4` | Day of the weekly review: Monday `0` ... Friday `4` ... Sunday `6`. |

Each person can also switch reminders, the nudge and the scheduled reviews off for themselves under *My account*.

## Gemini (optional)

Without a key everything works with built-in rule-based text. **With a key, AI is still used only for budgets whose owner
switched "AI helpers" on** (Budgets and sharing > Settings); see [PRIVACY.md](PRIVACY.md).

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | empty | Key from Google AI Studio. Keep it on a project without Cloud Billing. |
| `GEMINI_MODELS` | `gemini-3.5-flash,gemini-3.8-flash,gemini-3.5-flash-lite` | Tried in order for reviews and forecast notes. |
| `GEMINI_PARSE_MODELS` | `gemini-3.5-flash-lite,gemini-3.5-flash` | Cheap models for bank messages and pasted bulk text. |
| `INSIGHTS_DETAIL` | `totals` | What Gemini may see: `totals`, `patterns` or `full`. |
| `INSIGHTS_LANGUAGE` | `English` | Language of the coaching, for example `Persian (Farsi)`. |
| `INSIGHTS_MAX_CALLS_PER_DAY` | `6` | Per budget, per day. |
| `SMS_MAX_CALLS_PER_DAY` | `60` | Per budget, per day. |
| `BULK_AI_MAX_CALLS_PER_DAY` | `10` | Per budget, per day. |
| `FORECAST_MAX_CALLS_PER_DAY` | `6` | Per budget, per day. |
| `AI_GLOBAL_MAX_CALLS_PER_DAY` | `400` | One cap over **all** budgets together, so a crowd cannot use up your key. `0` = no global cap. |

## Look and performance

| Variable | Default | Meaning |
|---|---|---|
| `SMS_AMOUNT_DIVISOR` | `1` | Bank messages in Rial but budgets in Toman: `10`. |
| `MESSAGE_WIDTH` | `28` | Default length of the invisible ruler that makes Telegram messages the same width (`0` = off). Each person tunes theirs with `/width`. |
| `FORECAST_DEFAULT` | `all` | What `/forecast` shows without an argument: `all` (six charts, the most CPU) or one chart name. |

## Gone since version 3

`SHEET_ID` and `GOOGLE_CREDENTIALS_FILE` are no longer used. They are only needed once, for
`python -m didbaan import-sheet --google ...` (see [MIGRATION.md](MIGRATION.md)).
