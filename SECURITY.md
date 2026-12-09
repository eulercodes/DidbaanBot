# Security policy

## Reporting a vulnerability
Please **do not open a public issue** for security problems. Use GitHub's *Report a vulnerability* button on the
repository's **Security** tab (private advisory). Include what you found, how to reproduce it and the version
(`VERSION` in `bot/config.py`). You will get an answer within about a week.

## Supported versions
Only the latest release receives fixes.

## Handling secrets
This project needs three secrets: the Telegram bot token, the service-account JSON key and (optionally) a Gemini API key.
* Never commit them. `.gitignore` excludes `.env` and key files; CI runs a secret scanner.
* If one is exposed, **rotate it immediately**: BotFather `/revoke`; delete the service-account key in Google Cloud and create
  a new one; delete the Gemini key in AI Studio. Removing it from git history is not enough.
* Do not paste raw logs publicly without reading them.
* Only list Telegram ids you trust in `ALLOWED_USER_IDS`.
