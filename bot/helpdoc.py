"""The in-bot help guide: short topic pages that teach every button and command.

Pages are Telegram HTML. Rules that keep them valid: no <code> or <pre> inside a <blockquote>,
and every page stays well under Telegram's 4096 character limit (the tests check both, and also
that every menu button and every command is mentioned somewhere in the guide).
"""
import config
from util import esc

KEY_ORDER = ["start", "entries", "dates", "money", "reports", "find", "budget", "bulk", "auto", "commands", "care"]


def h(text):
    return f"<b><u>{esc(text)}</u></b>"


def _start():
    return f"""{h('Start here')}
Send /start to open the menu. The card at the top shows the month at a glance:
<blockquote>Spent 10,385,494 of 33,200,000  (31%)
\u2588\u2588\u2588\u2588\u2588\u2591\u2591\u2591\u2591\u2591\u2591\u2591\u2591\u2591\u2591\u2591
Left 22,814,506  |  about 2,074,046 a day for 11 days
Income 75,000,000  |  Net 64,614,506</blockquote>
<i>(example numbers)</i>

<b>How the buttons work</b>
Tap a button and the same message turns into the next question, so the chat stays tidy. Every question has <b>Back</b> (previous question) and <b>Cancel</b> (back to the menu).

<b>Buttons and typing</b>
Where a question has buttons you can tap one. Where it asks for a number or a text you can simply type it; I delete your typed answer to keep the chat clean.

<b>Typed /commands</b>
A /command always sends a <b>new</b> message, and any entry you were in the middle of is cancelled.

<b>Colours</b>
Red is for money going out and for cancelling or deleting, green is for income and Save, blue marks the main actions. (Needs an up-to-date Telegram app.)

<b>Message width</b>
I end every message with an invisible line so all the bubbles are the same width. If yours are not, send /width and tap <b>Wider</b> or <b>Narrower</b> (or pick <b>Compact</b>, <b>Standard</b>, <b>Wide</b> or <b>Maximum</b>) until the bubble stops growing and no blank line appears; <b>Off</b> turns it off. Phone and computer need different values, so it is saved per person.

<b>The menu keeps itself current</b>
At 00:00 I edit the menu card by myself to the new date and, in a new month, the new month's numbers. You never need to press anything or send /menu. (A menu you are not looking at any more, because you opened a question or a report in it, is left alone.)

<b>Everything is saved to the Google Sheet</b> the moment you tap Save, so the sheet is always the truth. Both of you can use the bot at the same time."""


def _entries():
    return f"""{h('Adding entries')}
<b>Add expense</b> and <b>Add income</b> ask, one at a time:
<blockquote>1. Category
2. Sub-category
3. Description
4. Amount
5. Date
6. Save</blockquote>
\u2022 Buttons are sorted by how often you use them. The description and amount buttons show your most common earlier ones for that sub-category, so a usual purchase is just a few taps.
\u2022 A step with only one choice is skipped (income has a single category).
\u2022 Amounts: <code>150000</code>, <code>150k</code> or <code>1.2m</code>. Persian digits work.
\u2022 For the description, <b>Skip</b> (or <b>Use: ...</b>) leaves it empty or uses the suggested name.

<b>From a bank message</b> (or /sms)
Paste or forward a bank SMS or app notification as a normal message. Gemini reads the amount, money in or out, the date and the payee, picks a category from your own list (or the one you used for that payee before) and I ask you to confirm with the usual buttons. Several messages pasted together become a list with <b>Save all</b>. The message is deleted from the chat afterwards and card-number-like digits are hidden before anything is sent. At the daily limit, or without Gemini, I still read the amount myself and you pick the category. Amounts in Rial but a sheet in Toman: set SMS_AMOUNT_DIVISOR=10 in .env.

<b>Repeat an entry</b> lists your latest different entries. Tap one and I only ask for the amount and date.

<b>Where it goes in the sheet</b>
The entry is placed in the rows of its own date. If that day already has entries, a new row is inserted right under them, so the sheet stays in date order and all formulas and charts keep working. The receipt tells you the sheet row.

<b>Heads up</b>
After an expense, if its category has used more than 85% of its monthly budget you get a warning under the receipt."""


def _dates():
    return f"""{h('Dates')}
The date question shows today in both calendars and has these buttons:
<blockquote>Continue  uses the default date (today)
Yesterday
Numbers: Jalali (switch)</blockquote>
<b>Type numbers to overwrite part of today's date</b>, day first:
\u2022 <code>08</code> changes only the day
\u2022 <code>06-08</code> changes the month and the day
\u2022 <code>1403-12-21</code> is a full date; nothing is taken from today

<b>Gregorian dates</b>
\u2022 A full Gregorian date is always recognised: <code>2026-10-30</code> or <code>30/10/2026</code>.
\u2022 Short forms (<code>08</code>, <code>06-08</code>) are read as Jalali by default. Tap <b>Numbers: Jalali (switch)</b> to read them as Gregorian instead; I remember your choice.
\u2022 Or start with a letter just for that entry: <code>g 10-30</code> for Gregorian, <code>j 08</code> for Jalali.

The sheet always stores the Jalali date. When you typed a Gregorian date the confirm screen shows <i>(from Gregorian ...)</i> so you can check it. Persian digits work everywhere. If I cannot read a date I show examples made from today's date."""


def _money():
    return f"""{h('Debts, goals and bills')}
<b>Pay a debt</b>
Pick the debt, then the amount (the first button is its minimum payment), sub-category, note and date. I record a Debt entry and lower that debt's balance in the Debt Tracker; the receipt shows the old and new balance.

<b>Save to a goal</b>
Pick the goal, the amount, sub-category, note and date. I record a Savings entry and raise the goal's saved amount.

<b>Bills</b>
Pick a bill, then either <b>Mark as paid</b> or <b>Mark as paid and log the expense</b> (which also asks for category, amount and date). The Paid flags reset by themselves on the first day of every Jalali month.

<b>Adding new ones</b>
More, then <b>Add a debt</b>, <b>Add a goal</b> or <b>Add a bill</b>. I ask for each detail in turn. Give debts and bills a <b>due day</b> (1 to 31) to get reminders; new items join the totals, charts and dashboard table by themselves.

<b>Undo</b>
A debt payment or goal deposit is reversed by <b>Undo last entry</b>, which also restores the balance."""


def _reports():
    return f"""{h('Reports and charts')}
<b>This month</b> (or /summary)
Income, expenses, debt payments, savings and net, then <b>Budget used</b> with a bar for each category. A red line means over budget; a line starting with ! is close to the limit. Use <code>/summary 1405-07</code> for another month.

<b>Dashboard</b> (or /dashboard)
One picture with six charts (spending, budget, trend, pace, debts, goals) in your sheet's own colours. Buttons under it show one chart at a time and move to the <b>Previous month</b> or <b>Next month</b>. Use <code>/dashboard 1405-07</code> to start at a month.

<b>Insights</b> (or /insights)
A button on the menu, like Dashboard: weekly, monthly and all-time reviews, how many AI reviews are left today, and what Gemini is allowed to see. When the daily AI limit is reached you get the built-in review with a short note saying so.

<b>Forecast</b> (or /forecast)
Where the month will end and by how much it may vary, this month and the next three, each category against its budget, goals and debts at today's pace, and which weekday costs most. The numbers and charts are made on the bot; <b>AI note</b> (or <code>/forecast notes</code>) adds a short written read by Gemini. It needs 3 full months of entries for the longer outlook.

<b>Debts and goals</b> (or /debts)
Progress bars for every debt and goal. Tap the collapsed <i>details</i> line to open it: what is left, the minimum payment, the due day, and about how many months the minimum payment needs.

<b>Month in review</b>
On the first day of each Jalali month I send you last month's numbers and charts automatically."""


def _find():
    return f"""{h('Search, history and undo')}
<b>Search</b>: /find or More, then <b>Search entries</b>
<code>/find coffee</code> or <code>/find coffee 1405-07</code> (a month limits it). Every word must match the category, sub-category, description or date; a number also matches an amount. You get the first 10 with these buttons:
\u2022 <b>Show all</b>: every match, 20 per page, with Previous and Next
\u2022 <b>Sum up</b>: income, expenses, net, average, largest, plus totals by month and by category
\u2022 <b>Sort</b>: newest, oldest or largest first
\u2022 <b>Export CSV</b>: a file you can open in Excel

<b>History</b> (menu button <b>History</b>, or /history)
Your entries, newest first, 10 per page. Tap <b>Older 10</b> to go further back and <b>Newer 10</b> to come forward again; <b>Newest</b> jumps back to the first page. Tap <b>Del 3</b> (the number in the list) and confirm to clear one entry. Deleting only clears the entry; it does not change a debt or goal balance.

<b>Undo last entry</b> (or /undo)
Takes back the latest entry made through the bot, by either of you. It clears Category to Amount but keeps the row's Date, Month and Type, and puts any debt or goal balance back. Use it right after a mistake; for older ones use History or fix the sheet."""


def _budget():
    return f"""{h('Budget and categories')}
<b>Edit budget</b> (More, then Edit budget)
Pick a category and type its new monthly budget. The menu card, budget bars and warnings use it straight away.

<b>Add a sub-category</b> (More)
Pick the category and type a name. It gets its own colour, close to the other colours of that category, in the Categories sheet.

<b>Add a category</b> (More)
Type its name, its first sub-category and a monthly budget (or tap <b>No budget</b>). It is added in one step to Categories, Budget Setup, the dashboard table and the charts, just above "Other". New categories are for expenses.

The <b>Debt</b> budget can follow the Debt Tracker: when its cell holds the sheet's formula it adds up the min. payments of debts that are not paid off yet, so it shrinks as you pay debts off. Typing an amount for it here makes it a fixed number instead.

<b>If you change the sheet yourself</b>
New or renamed categories, debts, goals, budgets and bills are picked up the next time you start an action, because the buttons are built from the sheet each time. Please do not move or delete the header rows; if the layout no longer matches I stop and say so instead of writing in the wrong place."""


def _bulk():
    return f"""{h('Bulk update (/bulk)')}
Updates a whole part of the sheet from an Excel file (or a .txt/.csv file, or rows pasted as a message), for example when categories were renamed and every old entry must follow. It exists <b>only as the typed command</b> /bulk: there is no button for it. <code>/bulk undo</code> takes the last one back.

<b>Steps</b>
1. Send /bulk and pick <b>Transactions</b>, <b>Categories</b>, <b>Budget Setup</b>, <b>Debt Tracker</b>, <b>Goals</b> or <b>Dashboard bills</b>.
2. Tap <b>Download current data (xlsx)</b>, edit the file in Excel and send it back here. Its header row must match the sheet's exactly; if it does not I show what is missing, unexpected or out of order.
3. Choose the <b>key</b>: the columns that identify a row (green buttons). Transactions default to Date + Description; add Amount when a day has two entries with the same description. <b>Row position</b> matches by line number instead. Names that are not in the Categories sheet are refused; <b>Unknown categories</b> allows them, only to restore a backup that holds old names.
Text works under the same strict rule: the first line must be the same header row, columns separated by a tab, | or ;. If the text has <b>no header row at all</b> (plain sentences), Gemini lays it out in the section's columns; every value is still checked and previewed, and nothing is written until Apply.
4. Read the preview: rows matched, rows and cells to change, skipped rows and the first changes. <b>Report (CSV)</b> lists everything; <b>Change key</b> goes back; <b>Apply</b> writes.

<b>Safety</b>
• Before anything is written I send a backup .xlsx of the current data. Sending it to /bulk restores it.
• Formula columns (Month, Type, the progress columns) are never written, blank cells never erase data, and new values are checked: categories must exist, numbers must be numbers, hex colours and dates must be valid. Gregorian dates are converted.
• Only existing rows are updated. Rows are never added or removed, so formulas and charts are untouched; file rows that are not in the sheet are listed as skipped.
• If the sheet changed after the preview, nothing is written.
• <b>Undo this update</b> (or /bulk undo) puts back every cell that still holds what the update wrote."""


def _auto():
    insights_day = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][config.INSIGHTS_WEEKDAY % 7]
    return f"""{h('Reminders and automatic jobs')}
<b>Daily reminder</b> at {config.REMINDER_HOUR:02d}:00
\u2022 debt payments and unpaid bills due in 3 days, tomorrow and today
\u2022 overdue unpaid bills, every day until you mark them paid
\u2022 on Fridays, any category above 85% of its budget
A debt you already paid through the bot this month is not reminded again. Reminders need a <b>due day</b> on the debt or bill.

<b>Evening nudge</b>{f' at {config.NUDGE_HOUR:02d}:00' if config.NUDGE_HOUR >= 0 else ' (switched off)'}
If nothing was logged today I ask whether there is anything to add.

<b>Menu card</b>
At 00:00 the date and numbers on your menu update by themselves, also after the bot was restarted.

<b>Month in review</b>
On the first of each Jalali month: last month's numbers and charts.

<b>Coaching</b> (/insights)
Looks for what totals do not show: vague entries that hide where money goes, many small purchases that could be batched, loans recorded as income or expenses, what happens to the money after a big income, months that end below zero, and how steadily you save, plus how far your goals are from what you save. Each point comes with a next step and an amount.
Every {insights_day} at {config.INSIGHTS_HOUR:02d}:00 and on the 1st of each month. /insights month, /insights all (the whole history) any time, /insights off to stop the scheduled ones.
All numbers are worked out on the bot; Gemini only writes the advice. /insights privacy shows exactly what it is allowed to see (totals only, totals and patterns, or your entries), which is set in .env. If Gemini is off, out of quota or the daily limit is reached, a plain rule-based version is sent and says why. Daily limits (set in .env): reviews INSIGHTS_MAX_CALLS_PER_DAY, bank messages SMS_MAX_CALLS_PER_DAY, bulk text BULK_AI_MAX_CALLS_PER_DAY, forecast notes FORECAST_MAX_CALLS_PER_DAY.

<b>Behind the scenes</b>
Every night I update the date the Goals sheet uses. When a new Jalali month starts I also move the dashboard's month selector to it and reset the bills' Paid flags.

<i>Both of you must have sent /start to me once to receive messages.</i>"""


def _commands():
    return f"""{h('All commands')}
/start or /menu  open the menu
/summary  this month's numbers, or <code>/summary 1405-07</code>
/dashboard  charts, or <code>/dashboard 1405-07</code>
/debts  debts and goals with progress
/history  all entries, newest first, 10 per page
/find  search entries, for example <code>/find coffee 1405-07</code>
/undo  take back the last entry
/cancel  stop what you are doing
/balance  tell me what you have in total, so the Balance line carries it over every month (Net is per month only)
/width  make every message the same width (tune it to your screen)
/bulk  update a part of the sheet from an .xlsx, .txt or .csv file or pasted rows (typed only)
/insights  reviews panel, or <code>/insights month</code>, <code>/insights all</code>
/forecast  forecast charts, or <code>/forecast notes</code>
/sms  how to add an entry from a bank message
/help  this guide, or <code>/help dates</code> to jump to a topic
/check  check that the sheet's ranges, totals and charts cover every row
/checkorder  list rows that are out of date order
/fixtypes  restore the Type formula where it was typed over
/setup  one-time sheet setup (run once)
/whoami  show your Telegram id

<i>Topics for /help: start, entries, dates, money, reports, find, budget, bulk, auto, commands, care.</i>"""


def _care():
    return f"""{h('Keeping the sheet healthy')}
<b>/check</b>
Verifies that every named range, total and chart covers all rows. If something is off it shows what and offers <b>Repair now</b>. Run it after you edited the sheet structure by hand.

<b>/checkorder</b>
Lists rows whose date is earlier than the row above. Move or fix those in the sheet; new entries are always placed by date.

<b>/fixtypes</b>
Some rows may have the Type typed over (for example a debt payment typed as Expense, which the dashboard then misses). This restores the formula after you confirm.

<b>/setup</b>
Run once: adds the Due Day column, fixes the debt totals and repairs chart ranges.

<b>If something looks wrong</b>
\u2022 <i>That button is no longer active</i>: the bot restarted. Send /start.
\u2022 <i>The sheet layout changed</i>: a header was moved or renamed. Put it back, then try again.
\u2022 <i>Not authorized</i>: only the two approved accounts can use the bot; the message shows the id to add.
\u2022 A wrong entry: Undo last entry, or History, or fix the cell in the sheet."""


BUILDERS = {"start": _start, "entries": _entries, "dates": _dates, "money": _money, "reports": _reports,
            "find": _find, "budget": _budget, "bulk": _bulk, "auto": _auto, "commands": _commands, "care": _care}
TITLES = {"start": "Start here", "entries": "Adding entries", "dates": "Dates",
          "money": "Debts, goals, bills", "reports": "Reports and charts", "find": "Search, history, undo",
          "budget": "Budget and categories", "bulk": "Bulk update", "auto": "Reminders", "commands": "All commands",
          "care": "Sheet health"}
ALIASES = {"date": "dates", "calendar": "dates", "gregorian": "dates", "jalali": "dates",
           "add": "entries", "expense": "entries", "income": "entries", "entry": "entries",
           "debt": "money", "debts": "money", "goal": "money", "goals": "money", "bill": "money",
           "bills": "money", "chart": "reports", "charts": "reports", "dashboard": "reports",
           "summary": "reports", "search": "find", "undo": "find", "recent": "find", "history": "find", "csv": "find",
           "category": "budget", "categories": "budget", "remind": "auto", "reminder": "auto",
           "reminders": "auto", "command": "commands", "commands": "commands", "check": "care",
           "bulk": "bulk", "upload": "bulk", "excel": "bulk", "xlsx": "bulk", "import": "bulk", "file": "bulk",
           "sheet": "care", "fix": "care", "setup": "care", "begin": "start", "buttons": "start"}


def topic_html(key):
    return BUILDERS[key]()


def index_html(note=None):
    out = [h("Help"), "Pick a topic below. Each page is short and shows exactly which button or command to use."]
    out.append("<blockquote>Quick start: send /start, tap Add expense, answer the questions, tap Save.</blockquote>")
    if note:
        out.append(f"<i>{esc(note)}</i>")
    return "\n".join(out)


def find_topic(text):
    """Maps what someone typed after /help ('dates', 'undo', 'bills') to a topic key, or None."""
    for word in text.lower().replace("/", " ").split():
        if word in BUILDERS:
            return word
        if word in ALIASES:
            return ALIASES[word]
        for k, title in TITLES.items():
            if word in title.lower():
                return k
    return None


def neighbours(key):
    i = KEY_ORDER.index(key)
    return KEY_ORDER[i - 1] if i > 0 else None, KEY_ORDER[i + 1] if i < len(KEY_ORDER) - 1 else None
