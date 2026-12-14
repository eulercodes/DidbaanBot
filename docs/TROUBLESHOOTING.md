# Troubleshooting

First step, always: `python -m didbaan doctor` (configuration) and `python -m didbaan db status` (schema).

## The bot does not answer
* `systemctl status didbaan-bot` / `docker compose logs`. Look for a traceback.
* *"This bot is private" / "invite-only"*: `SIGNUP_MODE` is `closed` or `invite`. Send `/whoami` (it always answers) and add
  the id to `ALLOWED_USER_IDS`, or send the person an invite code.
* `Conflict: terminated by other getUpdates request`: another copy of the bot is running with the same token.
* Wrong token: `401 Unauthorized` from api.telegram.org. Check `TELEGRAM_BOT_TOKEN`.
* *"You are sending messages very fast"*: the per-person limit (`RATE_LIMIT_PER_MINUTE`) was hit.

## Database
* `could not connect` / `OperationalError`: check `DATABASE_URL`, that PostgreSQL is running, and the password.
* `database is locked` (SQLite): two processes write at once for a long time. Run one bot process per SQLite file, or move to PostgreSQL.
* After an update: `python -m didbaan db upgrade` runs the migrations by hand (the bot also does it at start).
* *Relation does not exist*: the migrations did not run; run `db upgrade`.

## People and sharing
* *"That code is not valid or has expired"*: codes last 7 days and work once. The owner makes a new one under *Budgets and sharing > Invite someone*.
* *"A couple budget holds 2 people and it is full"*: change the type under Settings (family holds 8, business 25) or remove a member.
* *"Only an owner can do that"* / *"view-only access"*: ask an owner to change your role under *Members*.
* *"/link CODE only works from a chat that is new to this bot"*: the second chat already has an account. Delete that account
  (`/account` > Delete my account) and link again, or just use the second app as a separate account and `/join` the same budgets.
* *I am the only owner and cannot leave*: make somebody else an owner first, or delete the budget.

## Gemini
| Log line | Meaning | Fix |
|---|---|---|
| `... models/<name>:generateContent "HTTP/1.1 404 Not Found"` | The model was retired or the name is wrong. | Update `GEMINI_MODELS` / `GEMINI_PARSE_MODELS` in your `.env` (it **overrides** the built-in defaults), restart. |
| `503 Service Unavailable` | Google is overloaded. | Nothing; the bot tries the next model. |
| `429` / "quota" in the bot message | Free-tier or daily cap reached. | Wait, or raise the `*_MAX_CALLS_PER_DAY` caps. |

"AI helpers are off for this budget" in a screen means the owner has not switched them on (*Budgets and sharing > Settings*). The
bot never needs Gemini: without a working key you get the rule-based review.

## High CPU on /forecast
Drawing the six-chart forecast costs about 1.4 s of CPU. On a quarter of a core that is several seconds. Set
`FORECAST_DEFAULT=month` (one chart); tapping the same chart again within a few minutes is free (cache). Make sure `DATA_DIR`
is writable: matplotlib's font cache lives in `DATA_DIR/mplconfig`.

## Numbers look wrong
* *Net does not match my money*: Net is one month. Send `/balance <what you have now>` to carry money over.
* *Debt payments don't move the Debt budget*: it only follows the debts' minimum payments while it is automatic; typing an amount
  for it in *Edit budget* makes it fixed.
* *An entry's category is missing from charts*: `/check` lists entries whose category was removed; add the category back under More.
* *Two people see different numbers*: they are in different budgets. *Budgets and sharing* shows which one is active.

## I leaked a token / key / invite code
* Telegram token: BotFather `/revoke`, update the env file, restart.
* Gemini key: delete it in Google AI Studio, create a new one.
* Database password: change it in PostgreSQL and in `DATABASE_URL`.
* Invite code: *Budgets and sharing > Invite someone > Cancel invitations* cancels every open one.
* If it reached a public git repository, rotating is mandatory; rewriting history alone is not enough.
