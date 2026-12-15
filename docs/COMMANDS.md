# Commands

Everything is also reachable from the buttons; commands are shortcuts. A typed command always answers in a new message.
Role needed: **V** viewer and up, **E** editor and up, **O** owner.

| Command | Role | What it does |
|---|---|---|
| `/start`, `/menu` | | Open the menu. New people are offered to start or join a budget. `/start CODE` joins with an invite code. |
| `/summary [1405-07]` | V | The month's numbers. |
| `/dashboard [1405-07]` | V | Charts for a month, with buttons for each chart. |
| `/debts` | V | Debts and goals with progress. |
| `/history` | V | All entries, newest first, 10 per page (E and up can delete). |
| `/find words [1405-07]` | V | Search entries; sum up, sort, export CSV. |
| `/insights [week\|month\|all\|privacy\|on\|off]` | V | Coaching reviews. `on`/`off` switch the scheduled ones for you. |
| `/forecast [month\|months\|cats\|goals\|weekday\|debts\|notes]` | V | Forecast charts, or the written notes. |
| `/undo` | E | Take back **your own** latest entry. |
| `/balance [amount]` | V / E | Show the balance; with an amount (E) tell the bot what you have in total. |
| `/recurring` | V / E | Entries that repeat every month (rent, salary, subscriptions). Editors add, pause, switch mode and delete. |
| `/sms [text]` | E | Add an entry from a bank message. A pasted message works without the command. |
| `/bulk`, `/bulk undo` | O | Update a part of the budget from a file or pasted rows. Typed only, no button. |
| `/export` | V | Everything in the budget as `.xlsx` and `.json`. |
| `/check` | V | Looks for entries without a category and similar problems. Changes nothing. |
| `/budgets` | V | Your budgets: members, invitations, settings, switching, leaving. |
| `/new` | | Start another budget. |
| `/join CODE` | | Join a budget with an invite code. |
| `/link` | | Use your account on a second chat app (see below). |
| `/account` | | Reminders, evening nudge, scheduled reviews, your name, linked apps, delete account. |
| `/width [n]` | | Telegram only: make every message the same width. |
| `/cancel` | | Stop what you are doing. |
| `/help [topic]` | | The in-bot guide. |
| `/whoami` | | Your id on this chat app (for `ALLOWED_USER_IDS`). |
| `/admin` | operator | Usage counts and health (last scheduler tick, job failures). Only for ids in `ADMIN_USER_IDS`; never shows budget data. |

**Linking a second app.** On the first app send `/link`; it shows `/link CODE`. Open the bot on the other app (it must be new
to the bot, with no budget of its own yet) and send that command. Both chats then show the same budgets.
