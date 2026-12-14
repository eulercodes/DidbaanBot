# Security policy

## Reporting a vulnerability
Please **do not open a public issue** for security problems. Use GitHub's *Report a vulnerability* button on the
repository's **Security** tab (private advisory). Include what you found, how to reproduce it and the version
(`VERSION` in `didbaan/config.py`). You will get an answer within about a week.

Especially welcome: any way for one person to read or change another person's budget, to join a budget without an
invite, to raise their own role, or to make the bot send somebody's data to somebody else.

## Supported versions
Only the latest release receives fixes.

## What protects people's data
* Every query on budget data is scoped to one workspace (`didbaan/store.py`), and a person only gets a workspace through a
  membership; roles (viewer, editor, owner) are checked in the engine before anything is written, also for buttons that
  are not on screen.
* Invite and link codes are random (about 40 bits), stored only as hashes, expire, work once by default, and guessing is
  rate limited.
* AI (Gemini) is off for every budget until an owner switches it on, and only summaries are sent (see docs/PRIVACY.md).
* The tests in `tests/test_sharing.py` try forged buttons, other people's ids and reused codes.

## Handling secrets
This project needs: the chat app tokens (Telegram, Bale), the database URL with its password and, optionally, a Gemini key.
* Never commit them. `.gitignore` excludes `.env` and key files; CI runs a secret scanner.
* If one is exposed, **rotate it immediately**: BotFather `/revoke`; change the database password; delete the Gemini key in
  AI Studio. Removing it from git history is not enough.
* Do not paste raw logs publicly without reading them.
* Database backups hold everybody's budgets: keep them private and encrypted (see docs/DEPLOYMENT.md).
* With `SIGNUP_MODE=open` anybody can start a budget. Use `invite` or `closed` if the bot is meant for a few people.
