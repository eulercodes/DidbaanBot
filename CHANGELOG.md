# Changelog

All notable changes. Format based on [Keep a Changelog](https://keepachangelog.com/); versions follow
[Semantic Versioning](https://semver.org/). The version is `VERSION` in `didbaan/config.py`.

## [4.1.0] - 2026-12-14

### Added
- **Recurring entries** (`/recurring`, More > Recurring entries): monthly rent, salary, subscriptions, posted by themselves or
  offered to the editors with Post / Skip buttons (first answer wins, repeated after 2 and 5 days). Shorter months use their last day,
  a day that already passed starts next month, missed months are never replayed. Each posts exactly once even when two people
  answer at the same moment. Migration `0002` adds the table.
- **Health check**: `python -m didbaan health` (database answers and the scheduler ticked in the last 3 minutes), used by a new
  Docker `HEALTHCHECK` and compose healthcheck.
- **Failure alerts**: a failing job or scheduler tick messages the operators in `ADMIN_USER_IDS` (at most once an hour per place, the
  kind of error only, never budget data). `/admin` shows the last tick and the failure count.

### Changed
- The menu card reads only the current month's entries plus one SQL total of the earlier ones (`WorkspaceStore.snapshot(since=...)`),
  so it stays fast for budgets with tens of thousands of entries. Tests prove its numbers and balance equal the full read.

### Fixed
- **SQLite lost updates**: with SQLite (the default database) two people changing the same row at the same moment, for example both
  paying one debt, could overwrite each other. SQLite transactions now start with `BEGIN IMMEDIATE`, so they run one after another
  (PostgreSQL was never affected: it locks rows). A regression test hammers a debt from six threads.
- Entries made by the new recurring job use the source value `recur`, which fits the 8-character column on PostgreSQL.

## [4.0.0] - 2026-12-11

Didbaan leaves Google Sheets: the data lives in a database, anybody can sign up through the bot and get a private budget,
budgets can be shared, and the bot no longer depends on Telegram. **Read [docs/MIGRATION.md](docs/MIGRATION.md) before updating;
your old sheet is imported with one command and is never modified.**

### Added
- **A real database**: SQLite (default, zero setup) or PostgreSQL (`DATABASE_URL`), with Alembic migrations that run at start.
  No Google API, quota or service account is needed any more.
- **Sign-up through the bot** with budget kinds *Just me*, *Couple*, *Family* and *Business* (each with its own starting
  categories and member limit). `SIGNUP_MODE` is `open`, `invite` or `closed`.
- **Private budgets that can be shared**: invite codes (hashed, expiring, single use), roles *owner / editor / viewer*, members,
  switching between budgets, leaving, deleting, `/new`, `/join`, `/budgets`, `/account`, `/export`. Receipts show who added an
  entry in a shared budget.
- **Platform independence**: the core (`didbaan/engine`) knows no chat app; adapters for **Telegram**, **Bale** (experimental),
  an in-memory chat used by the tests, and a terminal (`python -m didbaan console`). `/link` connects one person's Telegram and
  Bale accounts.
- Per-budget time zones and currency labels, per-person reminder switches, a global daily AI cap, rate limiting, `/admin` counts.
- `python -m didbaan` commands: `run`, `console`, `db`, `import-sheet` (xlsx or live Google Sheet, with `--dry-run`), `doctor`.
- 300+ tests, run on SQLite and PostgreSQL in CI: roles and isolation (including forged buttons), invites, linking, jobs, bulk
  update, the importer, migrations, both chat adapters.

### Changed
- **AI helpers are off for every budget until an owner switches them on**, even when `GEMINI_API_KEY` is set.
- `/undo` takes back *your* latest entry. `/bulk` is for owners, and an update is one all-or-nothing transaction.
- Entries are stored with real dates and a debt or goal balance moves in the same transaction as its entry.
- Modules moved into the `didbaan/` package; run with `python -m didbaan` (not `python bot.py`).
- Docker image, compose file (with an optional PostgreSQL service), systemd unit and CI updated; the CI runs every database test on
  PostgreSQL too.

### Removed
- Google Sheets storage, the sheet template, and the commands that repaired it: `/setup`, `/checkorder`, `/fixtypes`
  (`/check` now looks for entries whose category disappeared). The v3 template is kept as a test fixture.
- `SHEET_ID` and `GOOGLE_CREDENTIALS_FILE` (only the one-time import reads a sheet).

## [3.0.0] - 2026-12-08

### Fixed
- **Debt budget never counted debt payments.** The sheet's budget row was called "Debt Payments" while the category is
  "Debt". The bot now matches a budget row to its category by meaning, `/check` and `/setup` rename the row in Budget
  Setup, `_Calc` and the Dashboard, and the template uses the exact name. *Safe to spend* no longer includes the Debt
  budget, so the daily allowance is lower (and correct).
- **Template/bot disagreement on budget signs.** Budgets are stored negative for expenses; Dashboard and `_Calc`
  comparisons now use absolute values (% used, difference, status, Budget Utilization, over/under by). The Savings card
  no longer always says "target hit".
- Three chart ranges that stopped short of their tables (donut, budget vs actual, debt payoff).
- Two debts with the same name could update each other; debts and goals are now picked by row and name.
- AI messages cut off mid-way (thinking tokens used the reply budget). Thinking is capped, limits raised, and a reply that
  still hits the limit is retried on the next model.
- Gemini defaults updated after `gemini-2.5-flash` and `-flash-lite` were retired.
- `views.py` did not parse on Python 3.10 and 3.11 (backslash inside an f-string).
- The `httpx` INFO log printed the bot token in every Telegram URL; those loggers are now muted.

### Added
- `/balance`: an opening balance so a **Balance** line carries money over between months (Net is per month only).
- The Debt budget in the template is a formula: the sum of unpaid debts' minimum payments.
- `FORECAST_DEFAULT` to make `/forecast` open one chart instead of six.
- Test suite, CI, Docker, systemd unit, documentation, GitHub templates, public sheet template.

### Changed
- Lower CPU for charts: drawn without `pyplot`, capped at Telegram's 1280 px width, faster PNG compression, a four-picture
  cache, lower process priority, a persistent font cache in `DATA_DIR/mplconfig`.

## [2.x]
Private versions: Google-Sheet-backed entry flows, Jalali dates, history/search, debts, goals, bills, bulk update, SMS
reading, insights, forecast, same-width messages, `/check` repair.
