<p align="center">
  <img src="assets/banner.png" alt="DidbaanBot: your budget, watched from Telegram" width="100%">
</p>

<p align="center">
  <a href="https://github.com/eulercodes/DidbaanBot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/eulercodes/DidbaanBot/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB.svg?logo=python&logoColor=white">
  <img alt="Telegram bot" src="https://img.shields.io/badge/Telegram-bot-26A5E4.svg?logo=telegram&logoColor=white">
  <img alt="Lint: ruff" src="https://img.shields.io/badge/lint-ruff-261230.svg">
</p>

# DidbaanBot

**A Telegram budget bot that uses your own Google Sheet as its database.** Log an expense in a few taps, see where the
month stands, watch debts shrink and goals fill, and get a forecast of how the month will end. Dates are Jalali
(Persian) by default; Gregorian dates are understood too. *Didbaan* (دیدبان) means "lookout".

You own the data: it lives in a normal spreadsheet you can open, audit and edit. The bot runs on a tiny server of your own
(a quarter of a CPU core and about 250 MB of RAM is enough) and talks to nobody except Telegram, Google Sheets and,
optionally, Gemini.

<p align="center">
  <img src="assets/screenshots/dashboard.png" alt="Dashboard charts drawn by the bot from the demo data" width="85%">
  <br><sub>Dashboard drawn by the bot from the built-in demo data (no real figures).</sub>
</p>

<p align="center">
  <img src="assets/screenshots/forecast.png" alt="Forecast charts: month-end projection, outlook, categories, goals, weekdays, debts" width="85%">
  <br><sub>The six-chart forecast, also from demo data.</sub>
</p>

## Features

* **Fast entry**: buttons for income, expense, debt payment and savings; amounts like `150k` or `1.5m`; Persian digits;
  undo; history; search.
* **Jalali and Gregorian dates**: short forms like `08` or `06-08`, full dates in either calendar, converted for you.
* **Month at a glance**: income, expenses, debt, savings, net, **carried-over balance**, budget used per category,
  *safe to spend per day*.
* **Charts** in your own category colours: spending, budget used, income vs expenses, pace, debt payoff, goals.
* **Forecast**: projected month-end, the next months, category and goal forecasts, weekday pattern, debts at today's pace.
* **Debts, goals and bills** with due-day reminders. A **debt budget** that follows your unpaid debts' minimum payments.
* **Coaching** (optional, Gemini): weekly and monthly reviews that spot what totals hide, such as vague descriptions or
  loans logged as income. The bot computes every number; Gemini only phrases it. Works without a key.
* **Bank SMS reading** and **bulk updates** from an `.xlsx`, `.txt`, `.csv` or pasted rows.
* **Self-healing sheet**: `/check` verifies named ranges, totals, charts and names, and repairs them. New rows go *inside*
  tables so every formula grows with them.
* **Two people, one sheet**: allow several Telegram ids; each keeps their own preferences.
* **Small and polite**: charts are drawn in a short-lived process, cached, and capped to Telegram's image width.

## Quick start

```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cp .env.example .env            # then fill in token, sheet id, user id
cp ~/Downloads/your-key.json service_account.json
cd bot && ../venv/bin/python bot.py
```

You also need a bot token, the sheet from [`template/`](template/) and a service-account key shared on the sheet. The full
walk-through with every click is in **[docs/SETUP.md](docs/SETUP.md)**. Prefer containers?
`docker compose up -d --build` (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).

## How it works

```mermaid
flowchart LR
    U[You in Telegram] <-->|long polling| B[DidbaanBot]
    B <-->|Sheets API, service account| G[(Your Google Sheet)]
    B -.->|optional| Gm[Gemini]
```

No inbound ports, no database, no web server. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Documentation

| | |
|---|---|
| [Setup](docs/SETUP.md) | Bot, sheet, Google access, first run |
| [Deployment](docs/DEPLOYMENT.md) | Hetzner/any VPS with systemd, or Docker Compose, updates, backups |
| [Configuration](docs/CONFIGURATION.md) | Every environment variable |
| [User guide](docs/USER_GUIDE.md) | Dates, entries, bulk, SMS, forecast, insights, daily jobs |
| [Commands](docs/COMMANDS.md) | All slash commands |
| [Sheet template](docs/SHEET_TEMPLATE.md) | Tabs, conventions, importing into Google Sheets |
| [Architecture](docs/ARCHITECTURE.md) | Modules and design decisions |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Gemini errors, Google errors, CPU, wrong numbers |
| [Privacy](docs/PRIVACY.md) | What goes where, what Gemini can see |
| [Publishing on GitHub](docs/GITHUB_SETUP.md) | Repository description, topics, social preview, settings |

## Security in one paragraph

Only the Telegram ids you list can use the bot. Keep the bot token, Gemini key and service-account JSON out of git (they
are in `.gitignore`; CI runs a secret scanner). If a token leaks, revoke it with @BotFather. See
[SECURITY.md](SECURITY.md).

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
make test        # pytest, no network needed
make lint        # ruff
make shots       # redraw README pictures from the demo data
```

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md). Release history is in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). Not financial advice: the bot is a bookkeeping and forecasting aid.
