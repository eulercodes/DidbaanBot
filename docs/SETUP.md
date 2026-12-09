# Setup

From nothing to a working bot in about 20 minutes. You need a Telegram account, a Google account and a machine that stays
on (see [DEPLOYMENT.md](DEPLOYMENT.md) for a small VPS).

1. [Create the bot](#1-create-the-telegram-bot)
2. [Make your Google Sheet from the template](#2-make-your-google-sheet-from-the-template)
3. [Give the bot access to the sheet](#3-give-the-bot-access-to-the-sheet)
4. [Install and configure](#4-install-and-configure)
5. [First run](#5-first-run)
6. [Test on a copy first](#6-test-on-a-copy-first)

## 1. Create the Telegram bot

1. In Telegram open [@BotFather](https://t.me/BotFather) and send `/newbot`. Pick a name and a username ending in `bot`.
2. Copy the **token** it gives you. Treat it like a password: anyone with it controls your bot.
   If it ever leaks, send `/revoke` to BotFather and use the new token.
3. Optional polish, all from BotFather: `/setuserpic` (use `assets/logo.png`), `/setdescription`, `/setabouttext`.
4. Optional command menu (the bot does not register its own). Send `/setcommands`, choose your bot, and paste:

```text
start - open the menu
summary - this month's numbers
dashboard - charts
debts - debts and goals
history - all entries
find - search entries
undo - take back the last entry
balance - set or show your carried-over balance
forecast - forecast charts
insights - coaching reviews
bulk - bulk update from a file or pasted rows
sms - add an entry from a bank message
check - verify and repair the sheet
help - the guide
cancel - stop what you are doing
```

## 2. Make your Google Sheet from the template

1. Download [`template/DidbaanBot_Template.xlsx`](../template/DidbaanBot_Template.xlsx).
2. Go to [drive.google.com](https://drive.google.com) → **New → File upload**, upload it, then right-click →
   **Open with → Google Sheets** and choose **File → Save as Google Sheets**.
3. Open the **Read Me** tab, section 6, and do the manual double-checks Google needs after an import (chart types,
   conditional formatting, named ranges, freeze panes). [SHEET_TEMPLATE.md](SHEET_TEMPLATE.md) explains every tab.
4. The rows labelled `Example: ...` are sample data. Delete them (Transactions C:F, the Debt Tracker and Goals rows)
   when you start for real.
5. Copy the **sheet id** from the URL: `https://docs.google.com/spreadsheets/d/`**`THIS_PART`**`/edit`.

## 3. Give the bot access to the sheet

The bot reads and writes your sheet as a Google *service account* (a robot user), so you never share your own login.

1. Open [console.cloud.google.com](https://console.cloud.google.com), create a project (any name).
2. **APIs & Services → Library**: enable **Google Sheets API**.
3. **IAM & Admin → Service Accounts → Create service account** (no roles needed).
4. Open it → **Keys → Add key → Create new key → JSON**. A file downloads. Keep it private: it is a credential.
5. Open the JSON and copy the `client_email` (looks like `name@project.iam.gserviceaccount.com`).
6. In your sheet click **Share**, paste that email and give it **Editor** access.

## 4. Install and configure

Python 3.10 or newer.

```bash
git clone https://github.com/eulercodes/DidbaanBot.git
cd DidbaanBot
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
cp .env.example .env
cp /path/to/downloaded-key.json service_account.json
```

Edit `.env` (full list in [CONFIGURATION.md](CONFIGURATION.md)). The four values you must set:

| Variable | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from step 1 |
| `SHEET_ID` | the id from step 2 |
| `GOOGLE_CREDENTIALS_FILE` | `service_account.json` |
| `ALLOWED_USER_IDS` | start with `1`, replace after step 5 |

Never commit `.env` or the key file. The repository's `.gitignore` already excludes them.

## 5. First run

```bash
cd bot
../venv/bin/python bot.py
```

1. In Telegram open your bot, send `/whoami`. It replies with your numeric id (even though you are not allowed yet).
2. Stop the bot, put the id (comma separated if two people share the sheet) in `ALLOWED_USER_IDS`, start it again.
3. Send `/start`, then `/setup` once. `/setup` adds the Due Day column, fixes debt totals and repairs chart ranges.
4. Send `/balance 12m` (what you have in total right now) so the Balance line carries money over between months.

To keep it running after you close the terminal see [DEPLOYMENT.md](DEPLOYMENT.md).

## 6. Test on a copy first

The structural operations (new category, new debt, new bill) were tested against a simulation of Google Sheets, not
against every possible sheet. Before pointing the bot at a sheet that holds years of data:

1. In Google Sheets do **File → Make a copy** and put the copy's id in `SHEET_ID`.
2. Add a category, a debt, a bill and a few entries from Telegram.
3. Send `/check`. It must report that everything is consistent.
4. Switch `SHEET_ID` to the real sheet.

Google Sheets also keeps **File → Version history**, which is your safety net.
