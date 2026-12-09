# Commands

| Command | What it does |
|---|---|
| `/start` or `/menu` | Open the menu. The live menu card refreshes itself at midnight. |
| `/summary [1405-07]` | This month's numbers (income, expenses, debt, savings, net, balance, budget used). |
| `/dashboard [1405-07]` | Dashboard charts. |
| `/debts` | Debts and goals with progress. |
| `/history` | All entries, newest first, 10 per page. |
| `/find word [1405-07]` | Search entries, e.g. `/find coffee 1405-07`. |
| `/undo` | Take back the last entry (also restores a debt or goal balance it changed). |
| `/cancel` | Stop the current step-by-step entry. |
| `/balance [amount]` | Show or set the total you hold now so the Balance line carries over. `/balance 12m`. |
| `/forecast [kind]` | Forecast charts. `/forecast notes` adds a Gemini-written read. |
| `/insights [week\|month\|all\|off\|on\|privacy]` | Coaching reviews. |
| `/bulk` | Update a part of the sheet from an `.xlsx`/`.txt`/`.csv` file or pasted rows. |
| `/sms` | How to add an entry from a bank message (just forward or paste it). |
| `/width` | Tune the same-width message ruler to your screen. |
| `/help [topic]` | The guide. Topics: start, entries, dates, money, reports, find, budget, bulk, auto, commands, care. |
| `/check` | Verify named ranges, totals, chart ranges, budget names; offers **Repair now**. |
| `/checkorder` | List rows whose date is earlier than the row above. |
| `/fixtypes` | Restore the Type formula where it was typed over. |
| `/setup` | One-time sheet setup (run once). |
| `/whoami` | Show your Telegram id (works before you are allowed). |

Amounts accept `150000`, `150k`, `1.5m`, `1,500,000` and Persian digits. Dates: see the
[User guide](USER_GUIDE.md#dates).
