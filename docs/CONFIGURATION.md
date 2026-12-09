# Configuration

Everything is read from environment variables. For local runs put them in `.env` (copy `.env.example`); with systemd or
Docker pass them as `EnvironmentFile` / `env_file`. A missing optional variable uses the default shown.

## Required

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from @BotFather. |
| `SHEET_ID` | The long id in the sheet URL. |
| `GOOGLE_CREDENTIALS_FILE` | Path to the service-account JSON (default `service_account.json`). |
| `ALLOWED_USER_IDS` | Comma separated Telegram user ids allowed to use the bot. Send `/whoami` to find yours. Everyone else is ignored. |

## General

| Variable | Default | Meaning |
|---|---|---|
| `TIMEZONE` | `Asia/Tehran` | IANA zone used for "today", the midnight menu refresh and all reminders. |
| `REMINDER_HOUR` | `9` | Hour for the daily reminder (debts and bills due, Friday budget warning, monthly review on the 1st). |
| `NUDGE_HOUR` | `21` | Evening nudge if nothing was logged today. `-1` turns it off. |
| `DATA_DIR` | `data` | Where the bot keeps `state.json` (per-person settings, opening balance, AI counters) and the chart font cache. Must be writable and should be backed up. |
| `MESSAGE_WIDTH` | `28` | Default length of the invisible ruler that makes messages the same width (`0` = off). Each person can tune it with `/width`. |
| `FORECAST_DEFAULT` | `all` | What `/forecast` shows without an argument: `all` (six charts in one picture, the most CPU) or one of `month`, `months`, `cats`, `goals`, `weekday`, `debts`. |
| `SMS_AMOUNT_DIVISOR` | `1` | Bank messages in Rial but the sheet in Toman? Set `10`. |

## Gemini (all optional)

Without `GEMINI_API_KEY` the bot works fully; the weekly and monthly reviews use a rule-based text and SMS reading uses
the built-in parser only.

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | empty | Key from Google AI Studio. Use a project with no Cloud Billing so it can never cost money. |
| `GEMINI_MODELS` | `gemini-3.5-flash,gemini-3.8-flash,gemini-3.5-flash-lite` | Models for reviews and forecast notes, tried in order. A retired model (404) or an overloaded one (503) just moves on to the next. |
| `GEMINI_PARSE_MODELS` | `gemini-3.5-flash-lite,gemini-3.5-flash` | Cheap models for SMS reading and `/bulk` structuring. |
| `INSIGHTS_HOUR` | `19` | Hour of the weekly/monthly review. `-1` switches scheduled reviews off. |
| `INSIGHTS_WEEKDAY` | `4` | Monday=0 … Friday=4 … Sunday=6. |
| `INSIGHTS_DETAIL` | `totals` | What Gemini may see: `totals`, `patterns` or `full`. See [PRIVACY.md](PRIVACY.md). |
| `INSIGHTS_LANGUAGE` | `English` | Language of the written advice. |
| `INSIGHTS_MAX_CALLS_PER_DAY` | `6` | Hard daily cap for reviews. |
| `SMS_MAX_CALLS_PER_DAY` | `60` | Daily cap for AI SMS reading. |
| `BULK_AI_MAX_CALLS_PER_DAY` | `10` | Daily cap for AI structuring in `/bulk`. |
| `FORECAST_MAX_CALLS_PER_DAY` | `6` | Daily cap for the `/forecast notes` text. |

Model names change. If Google retires one the log shows `404 Not Found` for it; edit the list. See
[TROUBLESHOOTING.md](TROUBLESHOOTING.md#gemini).

## Resource tuning (small servers)

* Memory: charts are drawn in a short-lived child process, so the bot itself stays small. 256 MB is enough.
* CPU: drawing a chart is the expensive part (about 0.7 s of CPU for one chart, 1.4 s for the six-chart forecast). On a
  quarter of a core set `FORECAST_DEFAULT=month`; repeated taps on the same chart are served from a cache.
