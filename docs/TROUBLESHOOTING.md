# Troubleshooting

## The bot does not answer
* `systemctl status didbaan-bot` / `docker compose logs`. Look for a traceback.
* You are not in `ALLOWED_USER_IDS`: send `/whoami` (it always answers) and add the id.
* `Conflict: terminated by other getUpdates request`: another copy of the bot is running with the same token.
* Wrong token: `401 Unauthorized` from api.telegram.org. Check `TELEGRAM_BOT_TOKEN`.

## "Sheet layout changed" / it refuses to write
The bot found headers that no longer match. Undo the header edit (Version history helps), or restore the header text.
Moving or deleting header rows, reordering columns and renaming tabs are the unsafe edits.

## Google errors
* `SpreadsheetNotFound` / 404: wrong `SHEET_ID`, or the sheet is not shared with the service account's `client_email`.
* 403 `The caller does not have permission`: share as **Editor**, not Viewer.
* 403 / 429 quota: too many requests; wait a minute. The bot batches reads, so this is rare.
* `Google Sheets API has not been used in project ...`: enable the API in Google Cloud Console.

## Gemini
| Log line | Meaning | Fix |
|---|---|---|
| `... models/<name>:generateContent "HTTP/1.1 404 Not Found"` | The model was retired or the name is wrong. | Update `GEMINI_MODELS` / `GEMINI_PARSE_MODELS` in your `.env` (it **overrides** the built-in defaults), restart. |
| `503 Service Unavailable` | Google is overloaded. | Nothing; the bot tries the next model. |
| `429` / "quota" in the bot message | Free-tier or daily cap reached. | Wait, or raise the `*_MAX_CALLS_PER_DAY` caps. |
| AI message stops mid-sentence | Thinking tokens used the reply budget (fixed in v3: thinking is capped, limits raised, cut replies retried). | Update to v3. |

The bot never needs Gemini: without a working key you get the rule-based review.

## High CPU on /forecast
Drawing the six-chart forecast costs about 1.4 s of CPU. On a quarter of a core that is several seconds. Set
`FORECAST_DEFAULT=month` (one chart), and note that tapping the same chart again within a few minutes is free (cache).
Also make sure `DATA_DIR` is writable: matplotlib's font cache lives in `DATA_DIR/mplconfig`; if it cannot be written it
rebuilds the cache on every chart.

## Numbers look wrong
* *Net does not match my money*: Net is one month. Send `/balance <what you have now>` to carry money over.
* *Debt payments don't move the Debt budget*: the budget row must be named like the category (`Debt`). Run `/check`.
* *A row is counted as an expense but is a debt payment*: the Type formula was typed over; run `/fixtypes`.
* *Out-of-order dates*: `/checkorder`.
* After editing the sheet structure by hand: `/check`.

## Charts missing or squashed in the sheet after import
Follow the Read Me tab, section 6 (chart type, orientation, conditional formatting), then `/setup` and `/check`.

## I leaked my token / key
* Telegram token: BotFather → `/revoke`, update `.env`, restart.
* Gemini key: delete it in Google AI Studio, create a new one.
* Service-account key: delete the key in Cloud Console (IAM → Service accounts → Keys), create a new one.
* If it reached a public git repository, rotating is mandatory; rewriting history alone is not enough.
