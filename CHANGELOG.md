# Changelog

All notable changes. Format based on [Keep a Changelog](https://keepachangelog.com/); versions follow
[Semantic Versioning](https://semver.org/). The version is `VERSION` in `bot/config.py`.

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
