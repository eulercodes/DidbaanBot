<p align="center">
  <img src="assets/banner.png" alt="DidbaanBot: private budgets, shared in Telegram and Bale" width="100%">
</p>

<p align="center">
  <a href="https://github.com/eulercodes/DidbaanBot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/eulercodes/DidbaanBot/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB.svg?logo=python&logoColor=white">
  <img alt="SQLite and PostgreSQL" src="https://img.shields.io/badge/database-SQLite%20%7C%20PostgreSQL-336791.svg?logo=postgresql&logoColor=white">
  <img alt="Telegram and Bale" src="https://img.shields.io/badge/chat-Telegram%20%7C%20Bale-26A5E4.svg?logo=telegram&logoColor=white">
  <img alt="Lint: ruff" src="https://img.shields.io/badge/lint-ruff-261230.svg">
</p>

# DidbaanBot

**A budget bot for you, your partner, your family or your business.** Anybody can start a private budget by writing to the
bot, and share it with the people they choose. Log an expense in a few taps, see where the month stands, watch debts shrink
and goals fill, and get a forecast of how the month will end. Dates are Jalali (Persian) by default; Gregorian dates are
understood too. *Didbaan* (دیدبان) means "lookout".

Version 4 keeps everything in **your own database** (SQLite file, or PostgreSQL) instead of a Google Sheet, so there is no API
quota and nobody needs to be added to a sheet. The bot's logic does not depend on Telegram: Telegram and Bale are two thin
adapters over the same core.

<p align="center">
  <img src="assets/screenshots/start.png" alt="Starting a budget: just me, couple, family or business" width="31%">
  <img src="assets/screenshots/invite.png" alt="Inviting a partner with a one-time code" width="31%">
  <img src="assets/screenshots/join.png" alt="The partner joins with /join and sees the shared budget" width="31%">
  <br><sub>Real answers of the bot, drawn from the built-in test chat with made-up people.</sub>
</p>

<p align="center">
  <img src="assets/screenshots/dashboard.png" alt="Dashboard charts drawn by the bot from the demo data" width="85%">
  <br><sub>Dashboard drawn by the bot from the built-in demo data (no real figures).</sub>
</p>

## Features

* **Sign-up through the bot**: *Just me*, *Couple*, *Family* or *Business*, each with its own starting categories. Everybody gets a
  **private space**; nobody sees anybody else's.
* **Sharing**: invite a partner, relatives or staff with a one-time code and a role: **owner**, **editor** or **viewer**. Receipts
  show who added what; `/undo` takes back only your own entry. One person can belong to several budgets, and use the bot from
  Telegram *and* Bale with the same account.
* **Fast entry**: buttons for income, expense, debt payment and savings; amounts like `150k` or `1.5m`; Persian digits;
  undo; history; search; bank messages pasted straight into the chat.
* **Month at a glance**: income, expenses, debt, savings, net, **carried-over balance**, budget used per category,
  *safe to spend per day*, with charts in your own category colours.
* **Forecast**: projected month-end, the next months, category and goal forecasts, weekday pattern, debts at today's pace.
* **Recurring entries**: rent, salary and subscriptions that post themselves each month, or ask the editors to confirm.
* **Debts, goals and bills** with due-day reminders. A debt budget that follows your unpaid debts' minimum payments.
* **Coaching** (optional, Gemini): weekly and monthly reviews that spot what totals hide. The bot computes every number; Gemini only
  phrases it, and **only for budgets whose owner switched it on**. Works fully without a key.
* **Your data is yours**: `/export` gives everything as `.xlsx` and `.json`; leave a budget, delete it, delete your account.
* **Bulk update** from `.xlsx`, `.txt`, `.csv` or pasted rows: preview, backup, all-or-nothing, undo.
* **Small and polite**: about 250 MB of RAM; charts are drawn in a short-lived process and cached.

## Quick start

```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cp .env.example .env                       # put your TELEGRAM_BOT_TOKEN in it
./venv/bin/python -m didbaan doctor        # checks the configuration
./venv/bin/python -m didbaan               # creates the database on first start, then runs
```

No chat app yet? `./venv/bin/python -m didbaan console` lets you try the whole bot in your terminal (`:user 2` plays a second
person, so you can test sharing). Container fans: `docker compose up -d --build`, or with PostgreSQL
`docker compose --profile postgres up -d --build`. The full walk-through is in **[docs/SETUP.md](docs/SETUP.md)**.

**Coming from version 3 (Google Sheet)?** One command imports your sheet: see **[docs/MIGRATION.md](docs/MIGRATION.md)**.

## How it works

```mermaid
flowchart LR
    T[Telegram] <--> A1[adapter]
    B[Bale] <--> A2[adapter]
    A1 & A2 <-->|Incoming / actions| E[engine: screens, forms, roles, jobs]
    E --> S[WorkspaceStore + accounts]
    S <--> D[(SQLite or PostgreSQL)]
    E -.->|only if an owner switched AI on| G[Gemini]
```

Every query on budget data carries a workspace id and every write checks the person's role, including for buttons that are not
on screen. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Documentation

| | |
|---|---|
| [Setup](docs/SETUP.md) | Bot, configuration, first run |
| [Migration from v3](docs/MIGRATION.md) | Move a Google Sheet into the database |
| [Deployment](docs/DEPLOYMENT.md) | VPS with systemd or Docker Compose, PostgreSQL, updates, backups |
| [Configuration](docs/CONFIGURATION.md) | Every environment variable |
| [User guide](docs/USER_GUIDE.md) | Budgets and sharing, dates, entries, bulk, forecast, insights, daily jobs |
| [Commands](docs/COMMANDS.md) | All slash commands and who may use them |
| [Architecture](docs/ARCHITECTURE.md) | Layers, tenancy model, jobs, design decisions |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Database, sharing, Gemini, CPU, wrong numbers |
| [Privacy](docs/PRIVACY.md) | What goes where, who can see what, what Gemini can see |
| [Publishing on GitHub](docs/GITHUB_SETUP.md) | Repository description, topics, social preview, settings |

## Security in one paragraph

Only the members of a budget can see it. Sign-up can be `open`, `invite` or `closed`. Invite and link codes are random, hashed,
expiring and rate limited. Keep the bot tokens, the database URL and the Gemini key out of git (they are in `.gitignore`; CI runs
a secret scanner), and remember that **whoever runs the server can read the database**. See [SECURITY.md](SECURITY.md) and
[docs/PRIVACY.md](docs/PRIVACY.md).

## Status

Telegram and the database layer are the tested core. **Bale is experimental**: the adapter follows Bale's Telegram-like Bot API and is tested
against a stand-in server, not against Bale itself. Dates are shown in the Jalali calendar only (Gregorian input is understood).

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
make test        # pytest on SQLite, no network needed
make test-pg PG=postgresql://user:pass@localhost/didbaan_test    # the same tests on PostgreSQL as well
make lint        # ruff
make shots       # redraw README pictures (python scripts/make_screenshots.py, scripts/make_chat_shots.py)
```

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md). Release history is in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). Not financial advice: the bot is a bookkeeping and forecasting aid.
