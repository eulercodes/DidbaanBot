# User guide

Everything the bot does, in the order you meet it. The same text is available inside the bot with `/help`.

## Your budget, and sharing it

On your first `/start` you choose what to start: **Just me**, **Couple**, **Family** or **Business**, then a name and a currency
label. That creates a *budget*: a private space with its own categories, entries, debts, goals and bills. Nobody else can see
it unless you invite them.

* **Invite someone**: *More > Budgets and sharing > Invite someone* (owners only; a personal budget must first be changed to a couple,
  family or business budget). Pick a role, send the code. They open the bot and send `/join CODE`. A code works once and expires
  in 7 days.
* **Roles**: *owner* (everything, including members, settings and `/bulk`), *editor* (adds and changes entries and lists),
  *viewer* (only looks; the menu hides the buttons that write). A budget always keeps at least one owner.
* **In a shared budget** receipts say who added an entry, `/undo` takes back only *your* latest entry, and everybody gets their own
  reminders (switch them under *My account*).
* **More than one budget**: *Budgets and sharing > Switch budget* or `/new` for another one. Everything you do applies to the active one.
* **Two chat apps**: `/link` connects Telegram and Bale (or the other way round) to the same account.
* **Your data**: `/export` sends everything as `.xlsx` and `.json`. You can leave a budget, delete it (owners) or delete your account.
* **AI helpers** are off until an owner switches them on (*Settings > AI helpers*); see [PRIVACY.md](PRIVACY.md).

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
Persian digits work everywhere. Dates are stored as real calendar dates and always shown as Jalali, and the confirm screen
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

Messages use the chat app's rich text (Telegram; Bale gets a Markdown version), which needs no Premium account: bold and underlined headings,
quote cards, collapsible quotes for long details, and code blocks set to the "diff" language so
Telegram's highlighter colours money in green (`+`) and money out red (`-`). Buttons are coloured
too: expense red, income green, Save green, Cancel and Delete red, key actions blue.
Colour buttons need a Telegram app updated since February 2026; older apps show plain buttons.
Custom emoji are not used (they need Premium or a Fragment username for the bot).

## Help inside the bot

`/help` (or the **Help** button on the menu) opens a guide with eleven short topics: starting out,
adding entries, dates, debts/goals/bills, reports and charts, search and undo, budget and
categories, sharing and privacy, reminders and all commands. Each topic page has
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

Updates a whole part of your budget from an Excel file, for example when categories were renamed
and every old entry has to follow. It is for **owners** and **only reachable by typing `/bulk`**: no menu, More or Help
button opens it (a test enforces this). `/bulk undo` takes the last one back.

1. `/bulk`, then pick **Transactions, Categories, Budget, Debts, Goals** or
   **Bills**.
2. Tap **Download current data (xlsx)**, edit it in Excel, and send the file back. The header row must
   equal the table's header row exactly (same labels, same order; letter case and spaces do not
   matter). If not, the bot lists what is missing, unexpected or out of order. The header can be on
   any of the first rows and the sheet in the workbook can have any name when it holds only one. Files edited from a
   version 3 Google Sheet work too.
3. Choose the **key**: the columns that identify a row (green). Transactions default to
   Date + Description. Rows are found by those columns and every other input column is updated.
   When a key appears the same number of times in the file and in the budget, the n-th is paired with
   the n-th in order; when the counts differ it is skipped as *ambiguous* (add Amount to the key).
   **Row position** matches by line number instead.
4. Read the preview (matched, rows and cells to change, skipped rows, the first changes) or the
   **Report (CSV)**, then **Apply**.

What it guarantees:

* Nothing is written until you tap Apply. Before writing, the current data is sent back as a backup
  .xlsx (the same format, so it can be sent to `/bulk` again), the update is all-or-nothing (one database transaction), and if the data changed after the
  preview nothing is written.
* Computed columns (Month, Type, the progress columns) are never written, and blank cells never
  erase data. An entry's Type follows its category.
* New values are checked: categories and sub-categories must exist (and as a pair for
  Transactions), numbers must be numbers, colours valid hex, types valid, dates valid (Gregorian
  dates are converted to Jalali), due days 1 to 31, Paid? Yes or No, budgets keep the sign
  convention. Only values the file actually changes are checked, so old rows with legacy
  categories are left alone. Names that are not in your category list are refused unless you switch
  **Unknown categories** on, which is meant for restoring a backup that holds old names.
* Rows are never added or removed. File rows with no match are listed as skipped, never added.
* **Undo this update** (or `/bulk undo`) restores every cell that still holds what the update wrote.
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

## Recurring entries

*More > Recurring entries* (or `/recurring`) holds what happens every month: rent, salary, a subscription. Creating one is the
usual form (kind, category, note, amount) plus the **day of the month** and what to do on that day:

* **Post it by itself**: the entry is added on its day (at the reminder hour) and every member is told; History deletes it if it
  was wrong. Posted entries are marked as automatic, so `/undo` does not take them back.
* **Ask me to confirm**: every editor and owner gets a message with *Post it* and *Skip this month*. The first answer decides; the
  others see that it is handled. If nobody answers, the question is repeated two and five days later.

A shorter month uses its last day (day 31 means the 30th or the 29th). If a day has already passed when you create the entry, the first
one is next month. A month that was missed entirely (for example the bot was off) is not replayed. Each entry can be paused, switched between
the two modes, or deleted (entries it already posted stay). Viewers can look at the list but not change it.

## Where things are stored

* **Entries** are rows of the database with a real date, in whatever order you add them; every screen sorts by date.
  Undo and Delete remove the entry (it is kept out of every total). Undo also puts back the debt or goal balance it moved.
* **Debts, goals, bills**: a new item is added at the end of its list and counts in totals and charts at once.
* **Sub-category**: added inside its category with a new colour in the same hue family as the group.
* **Category**: added just above "Other" with its first sub-category and its own budget row, in one step.
* **Budgets**: one row per category; expense budgets are stored negative, income positive. The Debt row follows the minimum
  payments of your unpaid debts until you type a fixed amount.
* Everything a person records in one budget is invisible to every other budget.

## Daily and monthly jobs

* **Midnight (00:00, in the budget's time zone): the live menu card edits itself** to the new date and, in a new
  month, the new month's numbers, so nobody has to press anything or send /menu. Only the latest menu
  message of each person is refreshed, and only while it still shows the menu; if you opened a question or
  report in it, it is left alone. The scheduler runs every minute, so a restart or downtime never leaves a stale date.
* On a new Jalali month the bills' Paid? flags are reset.
* Reminder at `REMINDER_HOUR`: debts and unpaid bills due in 3 days, 1 day and today, overdue
  bills, and on Fridays a budget warning. On the 1st of a month it also sends last month's review.
* Evening nudge at `NUDGE_HOUR` if nothing was logged today (-1 disables it).
* Coaching (`insights.py`): a weekly review (`INSIGHTS_WEEKDAY`, Monday=0, default Friday) and a monthly review
  (the 1st) at `INSIGHTS_HOUR` (default 19, -1 disables), on demand with `/insights [week|month|all]`, switchable
  per person with `/insights off|on` or under *My account*. It looks for what totals hide: vague or empty descriptions, many small
  purchases worth batching, loans recorded as income or expenses, spending after income spikes, months ending
  below zero, saving consistency, and the gap between goals and savings. All numbers and savings levers are
  computed on the bot; Gemini only writes the advice.
  `INSIGHTS_DETAIL` decides what Gemini may see (`/insights privacy` shows the current level):
  `totals` (default) category totals only; `patterns` also the patterns found on the bot and labels that repeat
  3+ times, never one-off descriptions or names; `full` also the entries of the period with descriptions.
  On a free key Google may use what it receives to improve its products, so choose `patterns` or `full` knowingly,
  remembering that descriptions can contain other people's names.
  The operator sets `GEMINI_API_KEY` and the owner switches AI helpers on for the budget. Without those, or when Gemini fails or is out of
  quota, a rule-based message built from the same findings is sent. Keep the key on a project with no Cloud
  Billing so it can never cost money.

## Known limitations

* The Bale adapter is experimental: it follows Bale's Telegram-like Bot API and is tested against a stand-in server only.
* Dates are shown in the Jalali calendar. Gregorian dates are understood when you type them, but there is no Gregorian display mode yet.
* The bot works in private chats only (groups are ignored on purpose, so budgets are not exposed to a group).
* Colours inside code blocks come from Telegram's own highlighter, so they can vary between apps.
* New categories are expense categories. Income, Debt and Savings categories come with the budget.
* A bulk-update upload and preview live in memory, so a restart in the middle of one means starting `/bulk` again.
