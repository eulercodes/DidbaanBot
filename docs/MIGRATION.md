# Moving from DidbaanBot 3 (Google Sheet) to 4 (database)

Version 4 keeps the data in a database instead of a Google Sheet, so there is no Google API quota, no service account and no
single shared sheet: everybody gets their own private budget, and budgets can be shared. Your old data comes across with one
command. **Nothing in the old sheet is changed**, so you can always go back.

## 1. Back up
In Google Sheets: *File > Download > Microsoft Excel (.xlsx)*. Keep the file. Also keep `data/state.json` if you use `/balance`.

## 2. Install version 4 next to the old one
```bash
git pull   # or unpack the new release
./venv/bin/pip install -r requirements.txt
cp .env.example .env.new   # copy TELEGRAM_BOT_TOKEN and ALLOWED_USER_IDS across; add DATABASE_URL if you use PostgreSQL
```
Stop the old bot before starting the new one: Telegram allows one running bot per token.

## 3. Rehearse
```bash
python -m didbaan import-sheet --xlsx ~/Downloads/DidbaanBot.xlsx --owner telegram:YOUR_ID \
    --name "Our budget" --kind couple --state data/state.json --dry-run
```
It reads the file and prints what it found: categories, entries, budgets, debts, goals, bills, and every row it will skip
(for example a date that does not exist, or an amount of zero) with the reason. Nothing is written.

## 4. Import
Run the same command without `--dry-run`. `--owner` is the Telegram (or `bale:ID`) id of the person who will own the budget; they
need not have written to the bot yet. `--kind` is `personal`, `couple`, `family` or `business`. `--currency` is a label (`Toman`
by default). With a live sheet instead of a download: `pip install -r requirements-sheets.txt`, then
`--google SHEET_ID --creds service_account.json`.

What comes across: your categories and their colours, entries with dates (stored as real dates, still shown as Jalali), budgets (an
old "Debt Payments" row is matched to the Debt category and keeps following your debts' minimum payments), debts, goals, bills
and their Paid flags, and the opening balance. Entries added to the database this way cannot be taken back with `/undo`: use
History for those. If a Gemini key is set, AI helpers stay on for the imported budget (they were on before); the owner can
switch them off.

Running the import again with the same `--name` is refused, so you cannot double your data by accident.

## 5. Start the bot and invite the other person
```bash
python -m didbaan doctor     # checks the configuration
python -m didbaan            # creates the tables on first start, then runs
```
Everyone who was in `ALLOWED_USER_IDS` can now open the bot and start their own budget. If the old sheet was shared by two
people, the owner opens *More > Budgets and sharing > Invite someone* (the budget must be a couple or family budget) and sends
the code; the second person sends `/join CODE`.

## What is different
* Everybody has a private budget; sharing is by invitation with a role (owner, editor, viewer).
* `/undo` takes back your own latest entry, not anybody's.
* `/checkorder`, `/fixtypes` and `/setup` are gone: they repaired the sheet, which no longer exists. `/check` now looks for entries
  whose category has disappeared. `/export` gives you everything as `.xlsx` and `.json`.
* `/bulk` is owner only, and an update is all-or-nothing.
* The dashboard tab is gone: the bot draws the same numbers and charts itself, as before.
* Telegram buttons and commands keep their names, so nobody has to relearn anything.
