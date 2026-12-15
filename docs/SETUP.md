# Setup

From nothing to a working bot in about 10 minutes. You need a Telegram account (and/or Bale), and a machine that stays on
(see [DEPLOYMENT.md](DEPLOYMENT.md) for a small VPS). No Google account is needed any more.

1. [Create the bot](#1-create-the-bot)
2. [Install and configure](#2-install-and-configure)
3. [Try it without a chat app](#3-try-it-without-a-chat-app)
4. [First run](#4-first-run)
5. [Moving over a version 3 sheet](#5-moving-over-a-version-3-sheet)

## 1. Create the bot

**Telegram**
1. Open [@BotFather](https://t.me/BotFather) and send `/newbot`. Pick a name and a username ending in `bot`.
2. Copy the **token**. Treat it like a password: anyone with it controls your bot. If it leaks, send `/revoke`.
3. Optional polish: `/setuserpic` (use `assets/logo.png`), `/setdescription`, `/setabouttext`.
4. Optional command menu (the bot does not register its own). Send `/setcommands`, choose your bot, and paste:

```text
start - open the menu
summary - this month's numbers
dashboard - charts
debts - debts and goals
history - all entries
find - search entries
undo - take back your last entry
balance - show or set your carried-over balance
forecast - forecast charts
insights - coaching reviews
budgets - budgets, members and invitations
join - join a budget with an invite code
new - start another budget
account - reminders, linked apps, delete account
export - all your data as a file
link - use your account on a second chat app
sms - add an entry from a bank message
recurring - entries that repeat every month
check - look for problems in the data
help - the guide
cancel - stop what you are doing
```

**Bale (experimental)**: create a bot with Bale's bot father and copy its token into `BALE_BOT_TOKEN`. The Bale adapter follows
Bale's Telegram-like Bot API and is tested against a stand-in server only, so try it with a few people before relying on it.

## 2. Install and configure

```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cp .env.example .env            # then edit it
```

The minimum in `.env` is a token (`TELEGRAM_BOT_TOKEN` and/or `BALE_BOT_TOKEN`). Everything else has a default; the choices
that matter:

* **Who may sign up**: `SIGNUP_MODE=open` lets anybody start a budget; `invite` needs an invite code; `closed` only serves the ids in
  `ALLOWED_USER_IDS` (send `/whoami` to the bot to see an id). For a household use `closed`, then invite the others from inside the bot.
* **Database**: leave `DATABASE_URL` empty for a SQLite file in `data/`, or give a PostgreSQL URL (see [DEPLOYMENT.md](DEPLOYMENT.md)).
* **Gemini** (optional): `GEMINI_API_KEY`. Even with a key, AI is used only for budgets whose owner switches it on.

Every variable is described in [CONFIGURATION.md](CONFIGURATION.md).

## 3. Try it without a chat app

```bash
./venv/bin/python -m didbaan console
```

This talks to the whole bot in your terminal with a throw-away database (point `DATABASE_URL` or `DATA_DIR` elsewhere to keep it).
Type text or `/commands`, and a number to press that button. `:user 2 Bob` switches to a second person, so you can try inviting a
partner and seeing the shared budget from both sides.

## 4. First run

```bash
./venv/bin/python -m didbaan doctor      # checks the configuration
./venv/bin/python -m didbaan             # creates the tables on first start, then runs
```

Open the bot, send `/start`, choose **Just me**, **Couple**, **Family** or **Business**, name the budget and pick a currency
label. You land on the menu with a ready category list. Set monthly budgets under **More > Edit budget**, add an entry, and
open **Dashboard**. To share: **More > Budgets and sharing > Invite someone**, send the code, and the other person sends
`/join CODE`.

## 5. Moving over a version 3 sheet

See [MIGRATION.md](MIGRATION.md): one command moves categories, entries, budgets, debts, goals and bills into a budget.
