# Architecture

```mermaid
flowchart LR
    U[You in Telegram] <-->|long polling| B[bot.py]
    B --> S[sheets.py]
    S <-->|Sheets API| G[(Google Sheet)]
    B --> R[reports.py / forecast.py / insights.py]
    R --> V[views.py: Telegram HTML]
    R --> C[charts.py]
    C -->|JSON job, PNG back| W[[short-lived matplotlib process]]
    B --> A[ai.py]
    A -.->|optional| Gm[Gemini API]
    B --> D[(DATA_DIR/state.json)]
```

## Modules (`bot/`)

| File | Responsibility |
|---|---|
| `bot.py` | Telegram handlers, conversation flows, scheduled jobs. The only module that talks to Telegram. |
| `sheets.py` | Every read and write of the sheet: snapshot, placing rows by date, inserting categories/debts/bills, `/check` repair. Verifies header labels before writing. |
| `reports.py` | Pure maths on a *snapshot*: month summary, budget usage, safe-to-spend, balance. |
| `forecast.py` | Month-end projection, outlook, category and goal forecasts, weekday pattern (pure, about 20 ms). |
| `insights.py` | Finds what totals hide (vague descriptions, loans logged as income, …) and builds the weekly/monthly review. Gemini only phrases it. |
| `views.py` | Telegram HTML messages. |
| `charts.py` | Chart drawing. Runs matplotlib in a child process and caches the last four pictures. |
| `ai.py` | The one Gemini client: model fallback, timeouts, daily caps, reason codes. |
| `bulk.py`, `smsparse.py` | `/bulk` file/paste updates and bank-SMS reading. |
| `helpdoc.py` | The in-bot `/help` text. |
| `util.py`, `config.py` | Parsing, Jalali dates, colours; environment settings. |

## Design decisions

* **The sheet is the database.** There is no other store of money data, so you can always open, audit, or fix it by hand.
* **A snapshot, then pure functions.** `Sheet.snapshot()` reads once; reports/forecasts/views take that dict, which makes
  them fast and testable without Google (see `tests/demo.py`).
* **Charts in a child process.** matplotlib is large. Drawing in a short-lived process keeps the bot at a few tens of MB
  at rest and lets the OS reclaim everything afterwards. The job is JSON in, PNG out; identical jobs return the cached
  picture. The child runs at a lower priority and without `pyplot`.
* **Structural changes keep formulas intact.** New rows are inserted *inside* ranges so named ranges, totals, colour
  scales and charts grow with them; afterwards the same check as `/check` runs.
* **Numbers are computed locally; Gemini only writes prose.** Every figure in a review comes from the bot.
* **Fail soft.** Without a Gemini key, or when Gemini errors, rule-based text is used.

## State

`DATA_DIR/state.json`: per-person preferences (message width, calendar for short dates, insight switches), the opening
balance set by `/balance`, daily AI call counters, undo records and reminder bookkeeping. Safe to delete (you lose those
settings, not money data).

## Testing

`pytest` runs against a demo snapshot generated from the template (`tests/demo.py`), a mocked Gemini transport and a real
matplotlib render. Nothing talks to Telegram or Google.
