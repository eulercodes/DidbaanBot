# Privacy and data flow

DidbaanBot is self-hosted. There is no developer server and no telemetry.

| Data | Where it goes |
|---|---|
| Your entries | Your own Google Sheet, through your own service account. |
| Messages you send | Telegram (end-to-end encryption does **not** apply to bots; Telegram can read bot chats). |
| Bot settings and counters | `DATA_DIR/state.json` on your server. |
| Text for AI features | Google's Gemini API, only if you set `GEMINI_API_KEY`, and only the amount allowed below. |

## What Gemini can see (`INSIGHTS_DETAIL`)

| Level | Sent to Gemini |
|---|---|
| `totals` (default) | Category totals and numbers computed by the bot. No descriptions, no names. |
| `patterns` | Also patterns found locally and labels that repeat three or more times. Never one-off descriptions. |
| `full` | Also the period's entries with descriptions and dates. Descriptions can contain other people's names. |

Other AI uses: a bank message you forward with `/sms`, text you paste into `/bulk`, and the numbers behind
`/forecast notes`. `/insights privacy` shows the current level in the bot. On a free Gemini key Google may use submitted
content to improve its products, so choose the level knowingly. Use a key from a project without Cloud Billing.

## Access control
Only Telegram ids in `ALLOWED_USER_IDS` are served. Keep the token, the Gemini key and the service-account JSON out of
git (the repository's `.gitignore` and the `gitleaks` check in CI help). See [SECURITY.md](../SECURITY.md).
