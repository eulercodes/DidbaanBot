# User guide

Everything the bot does, in the order you meet it. The same text is available inside the bot with `/help`.

> Dates in the examples are Jalali (`1405-09-08`). Full dates in either calendar are always understood.

## Dates

The date prompt shows the default (today, in both calendars) and a **Continue** button that uses
it, plus Yesterday. Typing numbers overwrites parts of the default, day first:

| You send | What changes |
|---|---|
| `08` | only the day (same month and year as today) |
| `06-08` | the month and the day (same year as today) |
| `1403-12-21` | the full date, nothing is taken from today |

A full date in either calendar is always understood: `2026-10-30` and `30/10/2026` are detected as
Gregorian and converted. Short forms (`08`, `06-08`) are read as Jalali by default. To use the
Gregorian calendar for them, tap the **Numbers: Jalali (switch)** button (it is remembered for
next time) or start the entry with `g` (for example `g 10-30`); start with `j` to force Jalali.
Persian digits work everywhere. The sheet always stores the Jalali date, and the confirm screen
shows "(from Gregorian ...)" when a conversion happened.

## Messages: buttons edit, commands send new

Tapping buttons and answering a step rewrites one message in place, which keeps the chat tidy.
Typing a `/command` always sends a **new** message (the old message loses its buttons, and an
open step-by-step entry is cancelled), so what you ask for stays in the chat history.

## History (`/history`)

The **History** button (or `/history`) lists every entry, newest first, 10 per page. **Older 10** goes
further back, **Newer 10** comes forward, and **Newest** jumps to the first page. The numbers keep counting
across pages (11 to 20 on page 2) and match the **Del** buttons: tap one and confirm to clear that entry
(this only clears the row, it does not change a debt or goal balance). **Search** opens `/find`.

## Searching (`/find`)

`/find coffee`, `/find coffee 1405-07` (limit to a month), or More > Search entries. Every word
must match the category, sub-category, description or date; a number also matches an amount.
The result screen shows the first 10 and has buttons for: **Show all** (pages of 20, with
Previous and Next), **Sum up** (income, expenses, net, average, largest, plus totals by month
and by category), **Sort** (newest, oldest, largest) and **Export CSV** (opens in Excel with
Persian text intact). The sum always covers every match, not just the page you are looking at.

## Look and feel

Messages use Telegram's rich text, which needs no Premium account: bold and underlined headings,
quote cards, collapsible quotes for long details, and code blocks set to the "diff" language so
Telegram's highlighter colours money in green (`+`) and money out red (`-`). Buttons are coloured
too: expense red, income green, Save green, Cancel and Delete red, key actions blue.
Colour buttons need a Telegram app updated since February 2026; older apps show plain buttons.
Custom emoji are not used (they need Premium or a Fragment username for the bot).

## Help inside the bot

`/help` (or the **Help** button on the menu) opens a guide with ten short topics: starting out,
adding entries, dates, debts/goals/bills, reports and charts, search and undo, budget and
categories, reminders, all commands, and keeping the sheet healthy. Each topic page has
Previous / Next buttons and edits in place. Jump straight to one with `/help dates`,
`/help undo`, `/help bills`, `/help charts` and so on. The guide is checked by a test that fails
if any menu button or command is missing from it, so keep `helpdoc.py` updated when you add one.

## Same-width messages

A Telegram bubble is only as wide as its longest line, and a bot cannot set the width directly. So
every text message ends with an invisible line (blank Braille characters, which Telegram does not
trim) that stretches the bubble to one common width. The timestamp sits on that line, so it adds
almost no height. Chart images use the same wide shape so they fill the width alike.

Fonts and screens differ, so the right ruler length is different on a phone and on a computer.
Send `/width` (or More > Message width) and tap **Wider** until the bubble stops growing or a blank
line appears under the text, then **Narrower** once. The value is saved per person, so you and
Bita can each tune your own. `/width 30` sets it directly and `/width 0` turns it off. The default
for new people is `MESSAGE_WIDTH` in `.env`. Photos and files are not padded.

## Bulk update (`/bulk`)

Updates a whole section of the sheet from an Excel file, for example when categories were renamed
and every old entry has to follow. It is **only reachable by typing `/bulk`**: no menu, More or Help
button opens it (a test enforces this). `/bulk undo` takes the last one back.

1. `/bulk`, then pick **Transactions, Categories, Budget Setup, Debt Tracker, Goals** or
   **Dashboard bills**.
2. Tap **Download current data (xlsx)**, edit it in Excel, and send the file back. The header row must
   equal the sheet's header row exactly (same labels, same order; letter case and spaces do not
   matter). If not, the bot lists what is missing, unexpected or out of order. The header can be on
   any of the first rows and the sheet can have any name when the workbook has only one.
3. Choose the **key**: the columns that identify a row (green). Transactions default to
   Date + Description. Rows are found by those columns and every other input column is updated.
   When a key appears the same number of times in the file and the sheet, the n-th is paired with
   the n-th in order; when the counts differ it is skipped as *ambiguous* (add Amount to the key).
   **Row position** matches by line number instead.
4. Read the preview (matched, rows and cells to change, skipped rows, the first changes) or the
   **Report (CSV)**, then **Apply**.

What it guarantees:

* Nothing is written until you tap Apply. Before writing, the current data is sent back as a backup
  .xlsx (the same format, so it can be sent to `/bulk` again), and if the sheet changed after the
  preview nothing is written.
* Formula columns (Month, Type, the progress columns) are never written, and blank cells never
  erase data. Rows whose Type was typed over the formula get the formula back when their category
  changes.
* New values are checked: categories and sub-categories must exist (and as a pair for
  Transactions), numbers must be numbers, colours valid hex, types valid, dates valid (Gregorian
  dates are converted to Jalali), due days 1 to 31, Paid? Yes or No, budgets keep the sheet's sign
  convention. Only values the file actually changes are checked, so old rows with legacy
  categories are left alone. Names that are not in Categories are refused unless you switch
  **Unknown categories** on, which is meant for restoring a backup that holds old names.
* Rows are never added or removed, so named ranges, charts and formulas cannot break. File rows
  with no match are listed as skipped, never added.
* **Undo this update** (or `/bulk undo`) restores every cell that still holds what the update wrote.
  If a write fails part-way, the cells already written can still be undone.
* Uploads are limited to 5 MB and 20,000 rows, must be `.xlsx`, `.txt`, `.csv` or `.tsv` (text needs the same header row; text with no header row is laid out by Gemini, max 12,000 characters, then checked like everything else), are read only for their stored
  values (a formula in the file is never run), are processed in memory and are not kept.

## Bank messages (`/sms`)

Paste or forward a bank SMS or app notification to the bot as a normal message. A tiny prompt (about 200
tokens, with your category list as numbered pairs) asks Gemini for JSON only: amount, in/out, date as printed,
payee, category number. The bot validates everything, prefers the category you used before for the same
payee, and opens the normal confirm screen. Several messages in one paste give a list with **Save all**.
Possible duplicates (same date and amount) are flagged. The pasted message is deleted from the chat and
16-digit card-like numbers are masked before sending. Without a key, at the daily cap or on a Gemini error the
bot still reads the amount and direction itself and asks for the category. `SMS_AMOUNT_DIVISOR=10` converts
Rial to Toman.

## Forecast (`/forecast`)

Computed on the bot (repeatable, no quota): month-end projection from how past months filled up by the same day
(range from the lowest and highest share seen; big one-off payments kept apart), this month plus the next three,
category outlook against budget, goal and debt ETAs from what was actually paid in, weekday pattern. Charts are
drawn in the chart worker. **AI note** / `/forecast notes` asks Gemini for a short written read of those numbers. `/forecast` with no argument shows
`FORECAST_DEFAULT` (default `all`; a single chart such as `month` uses about half the CPU).

## Insights button and limits

`Insights` on the menu opens a panel (weekly, monthly, all time, what Gemini sees, AI calls left today).
Each Gemini feature has its own daily cap (`INSIGHTS_MAX_CALLS_PER_DAY`, `SMS_MAX_CALLS_PER_DAY`,
`BULK_AI_MAX_CALLS_PER_DAY`, `FORECAST_MAX_CALLS_PER_DAY`). When a cap is reached, or Google reports no quota,
the bot sends the built-in version and says why.

## Where new rows go (and why formulas stay intact)

* **Transactions**: an entry is placed inside the block of its own date. If that day still has an
  empty row, it is used. Otherwise a new row is inserted right after the last entry of that day.
  A date that is missing is inserted in chronological position. The new row copies its
  formatting and gets the Month and Type formulas for its own row. Because rows are inserted
  *inside* the ranges, every named range, chart and formula grows with them.
* **Undo / delete** clears only Category to Amount. Date, Month and Type are never touched.
* **Debts and goals**: a new item is added as the last one, inserted inside the table so totals,
  colour scales and charts include it.
* **Bills**: uses the next free row of the Dashboard bills table and copies its formatting,
  merged cells, Yes/No dropdown, status formula and conditional formats. When the table is full
  it adds a row above the spacer.
* **Sub-category**: inserted inside its category group with a new colour in the same hue family
  as the group, written as text and as the cell fill.
* **Category**: inserted just above "Other" in Categories (and its Top Categories list), Budget
  Setup, the `_Calc` helper table and the Dashboard category table, in one atomic request.
* After every structural change the bot runs the same check as `/check`: named ranges, totals,
  chart ranges and formulas that spell out the Categories range must all cover every row, and
  anything that did not grow is repaired.
* Before writing, the bot checks the header labels of each sheet. If the layout was changed so
  that it no longer matches, it refuses to write and tells you.

## Editing the sheet yourself

Safe and picked up automatically: any value or text in the tables (categories, sub-categories,
debts, goals, budgets, bills, descriptions), adding rows inside the tables, changing colours.
Buttons are rebuilt from the sheet every time you start an action.

Not safe: moving or deleting header rows, reordering columns, or renaming sheets. The bot will
stop with a message instead of writing in the wrong place.

## Daily and monthly jobs

* **Midnight (00:00, in your `TIMEZONE`): the live menu card edits itself** to the new date and, in a new
  month, the new month's numbers, so nobody has to press anything or send /menu. Only the latest menu
  message of each person is refreshed, and only while it still shows the menu; if you opened a question or
  report in it, it is left alone. A retry runs at 00:01, and a catch-up runs 20 seconds after the bot starts,
  so a restart or downtime never leaves a stale date.
* Nightly: updates the Goals "today" anchor. On a new Jalali month it sets the Dashboard month
  selector (`SelMonth`, Dashboard C5) to the new month and resets the bills' Paid? flags.
* Reminder at `REMINDER_HOUR`: debts and unpaid bills due in 3 days, 1 day and today, overdue
  bills, and on Fridays a budget warning. On the 1st of a month it also sends last month's review.
* Evening nudge at `NUDGE_HOUR` if nothing was logged today (-1 disables it).
* Coaching (`insights.py`): a weekly review (`INSIGHTS_WEEKDAY`, Monday=0, default Friday) and a monthly review
  (the 1st) at `INSIGHTS_HOUR` (default 19, -1 disables), on demand with `/insights [week|month|all]`, switchable
  per person with `/insights off|on`. It looks for what totals hide: vague or empty descriptions, many small
  purchases worth batching, loans recorded as income or expenses, spending after income spikes, months ending
  below zero, saving consistency, and the gap between goals and savings. All numbers and savings levers are
  computed on the bot; Gemini only writes the advice.
  `INSIGHTS_DETAIL` decides what Gemini may see (`/insights privacy` shows the current level):
  `totals` (default) category totals only; `patterns` also the patterns found on the bot and labels that repeat
  3+ times, never one-off descriptions or names; `full` also the entries of the period with descriptions.
  On a free key Google may use what it receives to improve its products, so choose `patterns` or `full` knowingly,
  remembering that descriptions can contain other people's names.
  Set `GEMINI_API_KEY` (optional `GEMINI_MODELS`, tried in order; `INSIGHTS_LANGUAGE`;
  `INSIGHTS_MAX_CALLS_PER_DAY`, default 6, a hard cap). Without a key, or when Gemini fails or is out of
  quota, a rule-based message built from the same findings is sent. Keep the key on a project with no Cloud
  Billing so it can never cost money.

## Known limitations

* The structural operations were tested against a simulation of the Google Sheets behaviour, not
  against your live sheet, so use the copy test in [SETUP.md](SETUP.md#6-test-on-a-copy-first).
* Entries from the earlier test version of the bot may sit out of date order. `/checkorder` lists
  them; move them by hand.
* The Dashboard bills table sits in a fixed spot; its header labels are how the bot finds it.
* Colours inside code blocks come from Telegram's own highlighter, so they can vary between apps.
* New categories are expense categories. Income, Debt and Savings categories are fixed.
