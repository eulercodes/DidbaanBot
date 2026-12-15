"""The in-bot help guide: short topic pages that teach every button and command.

Pages use the small HTML dialect of the core (adapters convert it for other chat apps). Rules that keep them valid: no <code> or <pre> inside a <blockquote>,
and every page stays well under Telegram's 4096 character limit (the tests check both, and also
that every menu button and every command is mentioned somewhere in the guide).
"""
from didbaan import config
from didbaan.util import esc

KEY_ORDER = ["start", "entries", "dates", "money", "reports", "find", "budget", "share", "bulk", "auto", "commands"]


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

<b>Everything is saved to your budget</b> the moment you tap Save. If you share a budget, everybody in it sees the same data at once and can use the bot at the same time. Several budgets? <b>Budgets and sharing</b> in More switches between them."""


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
Paste or forward a bank SMS or app notification as a normal message. I read the amount, money in or out, the date and the payee and suggest a category from your own list (or the one you used for that payee before), then ask you to confirm with the usual buttons. If an owner switched on AI helpers, Gemini does the reading; otherwise the built-in reader does. Several messages pasted together become a list with <b>Save all</b>. The message is deleted from the chat afterwards and card-number-like digits are hidden before anything is sent to Gemini. Without AI helpers, or at the daily limit, I still read the amount myself and you pick the category. Amounts in Rial but a budget in Toman: the person who runs the bot can set SMS_AMOUNT_DIVISOR=10.

<b>Repeat an entry</b> lists your latest different entries. Tap one and I only ask for the amount and date.

<b>Who added it</b>
Entries are kept by their date, wherever you add them. In a budget with more than one person the receipt says who added the entry. <b>Viewers</b> cannot add entries.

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

Dates are stored as real calendar dates and always shown as Jalali. When you typed a Gregorian date the confirm screen shows <i>(from Gregorian ...)</i> so you can check it. Persian digits work everywhere. If I cannot read a date I show examples made from today's date."""


def _money():
    return f"""{h('Debts, goals and bills')}
<b>Pay a debt</b>
Pick the debt, then the amount (the first button is its minimum payment), sub-category, note and date. I record a Debt entry and lower that debt's balance; the receipt shows the old and new balance.

<b>Save to a goal</b>
Pick the goal, the amount, sub-category, note and date. I record a Savings entry and raise the goal's saved amount.

<b>Bills</b>
Pick a bill, then either <b>Mark as paid</b> or <b>Mark as paid and log the expense</b> (which also asks for category, amount and date). The Paid flags reset by themselves on the first day of every Jalali month.

<b>Adding new ones</b>
More, then <b>Add a debt</b>, <b>Add a goal</b> or <b>Add a bill</b>. I ask for each detail in turn. Give debts and bills a <b>due day</b> (1 to 31) to get reminders; new items join the totals and charts by themselves.

<b>Recurring entries</b>
More, then <b>Recurring entries</b> (or /recurring): rent, salary, subscriptions that happen every month. Pick the kind, category, note, amount and the <b>day of the month</b> (a shorter month uses its last day), then choose what happens on that day: <b>Post it by itself</b>, or <b>Ask me to confirm</b> (every editor gets a message with Post it and Skip this month; whoever answers first decides). Each one can be paused, switched between the two modes or deleted from its own screen. If the day has already passed when you create one, the first posting is next month. Months that were missed are never replayed.

<b>Undo</b>
A debt payment or goal deposit is reversed by <b>Undo last entry</b>, which also restores the balance."""


def _reports():
    return f"""{h('Reports and charts')}
<b>This month</b> (or /summary)
Income, expenses, debt payments, savings and net, then <b>Budget used</b> with a bar for each category. A red line means over budget; a line starting with ! is close to the limit. Use <code>/summary 1405-07</code> for another month.

<b>Dashboard</b> (or /dashboard)
One picture with six charts (spending, budget, trend, pace, debts, goals) in your category colours. Buttons under it show one chart at a time and move to the <b>Previous month</b> or <b>Next month</b>. Use <code>/dashboard 1405-07</code> to start at a month.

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
Takes back the latest entry <b>you</b> added through the bot (not other people's) and puts any debt or goal balance back. Use it right after a mistake; for older entries use History, where editors and owners can delete any entry."""


def _budget():
    return f"""{h('Budget and categories')}
<b>Edit budget</b> (More, then Edit budget)
Pick a category and type its new monthly budget. The menu card, budget bars and warnings use it straight away.

<b>Add a sub-category</b> (More)
Pick the category and type a name. It gets its own colour, close to the other colours of that category.

<b>Add a category</b> (More)
Type its name, its first sub-category and a monthly budget (or tap <b>No budget</b>). It gets its own budget row and shows up in the charts, just above "Other". New categories are for expenses.

The <b>Debt</b> budget follows your debts: it adds up the minimum payments of debts that are not paid off yet, so it shrinks as you pay debts off. Typing an amount for it here makes it a fixed number instead.

<b>Who may change what</b>
Editors and owners can change budgets, categories, debts, goals and bills. Viewers can only look."""


def _bulk():
    return f"""{h('Bulk update (/bulk)')}
Updates a whole part of your budget from an Excel file (or a .txt/.csv file, or rows pasted as a message), for example when categories were renamed and every old entry must follow. It is for <b>owners</b> and exists <b>only as the typed command</b> /bulk: there is no button for it. <code>/bulk undo</code> takes the last one back.

<b>Steps</b>
1. Send /bulk and pick <b>Transactions</b>, <b>Categories</b>, <b>Budget</b>, <b>Debts</b>, <b>Goals</b> or <b>Bills</b>.
2. Tap <b>Download current data (xlsx)</b>, edit the file in Excel and send it back here. Its header row must match exactly; if it does not I show what is missing, unexpected or out of order.
3. Choose the <b>key</b>: the columns that identify a row (green buttons). Transactions default to Date + Description; add Amount when a day has two entries with the same description. <b>Row position</b> matches by line number instead. Names that are not in your category list are refused; <b>Unknown categories</b> allows them, only to restore a backup that holds old names.
Text works under the same strict rule: the first line must be the same header row, columns separated by a tab, | or ;. If the text has <b>no header row at all</b> (plain sentences) and AI helpers are on, Gemini lays it out in the section's columns; every value is still checked and previewed, and nothing is written until Apply.
4. Read the preview: rows matched, rows and cells to change, skipped rows and the first changes. <b>Report (CSV)</b> lists everything; <b>Change key</b> goes back; <b>Apply</b> writes.

<b>Safety</b>
• Before anything is written I send a backup .xlsx of the current data. Sending it to /bulk restores it.
• Computed columns (Month, Type, the progress columns) are never written, blank cells never erase data, and new values are checked: categories must exist, numbers must be numbers, hex colours and dates must be valid. Gregorian dates are converted.
• Only existing rows are updated. Rows are never added or removed; file rows that are not in your budget are listed as skipped.
• The update is all-or-nothing: it either happens completely or not at all. If the data changed after the preview, nothing is written.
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
Every {insights_day} at {config.INSIGHTS_HOUR:02d}:00 and on the 1st of each month. /insights month, /insights all (the whole history) any time, /insights off to stop the scheduled ones for you (or use My account).
All numbers are worked out on the bot; Gemini only writes the advice, and only if an owner switched AI helpers on for the budget. /insights privacy shows exactly what it is allowed to see (totals only, totals and patterns, or your entries), which the person running the bot sets. If Gemini is off, out of quota or the daily limit is reached, a plain rule-based version is sent and says why. Daily limits (set in .env): reviews INSIGHTS_MAX_CALLS_PER_DAY, bank messages SMS_MAX_CALLS_PER_DAY, bulk text BULK_AI_MAX_CALLS_PER_DAY, forecast notes FORECAST_MAX_CALLS_PER_DAY.

<b>Behind the scenes</b>
When a new Jalali month starts I reset the bills' Paid flags.

<b>Your switches</b>
Under <b>My account</b> you can turn the reminders, the evening nudge and the scheduled reviews on or off for yourself. Everybody in a shared budget gets their own.

<i>Everybody must have sent /start to the bot once to receive messages.</i>"""


def _commands():
    return f"""{h('All commands')}
/start or /menu  open the menu
/summary  this month's numbers, or <code>/summary 1405-07</code>
/dashboard  charts, or <code>/dashboard 1405-07</code>
/debts  debts and goals with progress
/history  all entries, newest first, 10 per page
/find  search entries, for example <code>/find coffee 1405-07</code>
/undo  take back your last entry
/cancel  stop what you are doing
/balance  tell me what you have in total, so the Balance line carries it over every month (Net is per month only)
/width  make every message the same width (tune it to your screen)
/bulk  update a part of the budget from an .xlsx, .txt or .csv file or pasted rows (owners, typed only)
/insights  reviews panel, or <code>/insights month</code>, <code>/insights all</code>
/forecast  forecast charts, or <code>/forecast notes</code>
/sms  how to add an entry from a bank message
/recurring  entries that repeat every month
/budgets  your budgets, members and invitations
/new  start another budget
/join  join a budget with an invite code, for example <code>/join ABCD-EFGH</code>
/link  use your account on a second chat app
/account  reminders, your name, linked apps, delete account
/export  all your data as a spreadsheet and JSON
/check  look for problems in the data
/help  this guide, or <code>/help dates</code> to jump to a topic
/whoami  show your id on this chat app

<i>Topics for /help: start, entries, dates, money, reports, find, budget, share, bulk, auto, commands.</i>"""


def _share():
    return f"""{h('Budgets, sharing and privacy')}
<b>Budgets</b>
Everything you record lives in a <b>budget</b>: a private space of its own. Start one as <b>Just me</b>, <b>Couple</b>, <b>Family</b> or <b>Business</b>; the type sets how many people fit (1, 2, 8 and 25) and what the starting categories are. You can have several budgets and switch with <b>Budgets and sharing</b> in More (or /budgets).

<b>Sharing</b>
An owner taps <b>Invite someone</b>, picks a role and sends the code. The other person opens the bot and sends <code>/join ABCD-EFGH</code> (the code works once and expires in 7 days). A personal budget is for one person: change its type under Settings to share it.

<b>Roles</b>
<b>Owner</b>: everything, including members, invites, settings and /bulk. <b>Editor</b>: adds and changes entries and lists. <b>Viewer</b>: can only look. A budget always keeps at least one owner. Owners can remove people or change roles under <b>Members</b>.

<b>My account</b>
<b>My account</b> in More (or /account): your name, reminders, a link to another chat app, your data and deleting your account. To use the same account on a second chat app, send /link here and the shown <code>/link CODE</code> there, from a chat that is new to the bot.

<b>Your data</b>
/export sends everything in the budget as a spreadsheet and as JSON. Deleting a budget removes all its data for everyone in it; deleting your account removes you and every budget nobody else uses.

<b>Privacy</b>
Only the people in a budget can see it. The person who runs the bot can see technical counts but the bot gives no screen for budget contents. Gemini is used only when an owner switches AI helpers on, and then only for the summaries described in /insights privacy.

<b>If something looks wrong</b>
\u2022 <i>That button is no longer active</i>: send /start.
\u2022 <i>Only an owner can do that</i>: ask an owner of the budget.
\u2022 /check lists entries whose category no longer exists. A wrong entry: Undo last entry, or History."""


BUILDERS = {"start": _start, "entries": _entries, "dates": _dates, "money": _money, "reports": _reports,
            "find": _find, "budget": _budget, "share": _share, "bulk": _bulk, "auto": _auto, "commands": _commands}
TITLES = {"start": "Start here", "entries": "Adding entries", "dates": "Dates",
          "money": "Debts, goals, bills", "reports": "Reports and charts", "find": "Search, history, undo",
          "budget": "Budget and categories", "share": "Sharing and privacy", "bulk": "Bulk update", "auto": "Reminders",
          "commands": "All commands"}
ALIASES = {"date": "dates", "calendar": "dates", "gregorian": "dates", "jalali": "dates",
           "add": "entries", "expense": "entries", "income": "entries", "entry": "entries",
           "debt": "money", "debts": "money", "goal": "money", "goals": "money", "bill": "money",
           "bills": "money", "chart": "reports", "charts": "reports", "dashboard": "reports",
           "summary": "reports", "search": "find", "undo": "find", "recent": "find", "history": "find", "csv": "find",
           "category": "budget", "categories": "budget", "remind": "auto", "reminder": "auto",
           "reminders": "auto", "command": "commands", "commands": "commands", "check": "share",
           "bulk": "bulk", "upload": "bulk", "excel": "bulk", "xlsx": "bulk", "import": "bulk", "file": "bulk",
           "sheet": "share", "share": "share", "sharing": "share", "invite": "share", "member": "share", "members": "share",
           "account": "share", "privacy": "share", "link": "share", "join": "share", "export": "share", "role": "share",
           "roles": "share", "begin": "start", "buttons": "start"}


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
