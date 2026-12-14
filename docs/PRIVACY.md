# Privacy and data flow

Didbaan is self-hosted: whoever runs the bot hosts everybody's data. There is no developer server and no telemetry.

| Data | Where it goes |
|---|---|
| Budgets, entries, members | The bot's database (SQLite file or PostgreSQL) on the operator's server. |
| Messages you send | Telegram or Bale. Bot chats are **not** end-to-end encrypted; the chat service can read them. |
| Text for AI features | Google's Gemini API, only if the operator set `GEMINI_API_KEY` **and** an owner of that budget switched "AI helpers" on, and only the amount allowed below. |

## Who can see what
* Only the people in a budget (its members) can see it. A budget is private to its members; there is no screen in the bot that
  shows one budget to a person who is not in it.
* **The operator** (the person running the server) can technically read the database. Tell your users who that is. `/admin` shows
  counts only, but the operator can open the database directly. If you use someone else's bot, assume its operator can see your data.
* Roles: owners manage members and settings; editors change data; viewers only look. Members can see each other's names and
  who added an entry in a shared budget.
* People can `/export` everything in their budget, leave a budget, and delete their account. Deleting a budget removes its data
  for all members; deleting an account removes the person and every budget nobody else uses. Backups are kept by the operator
  and are not touched by either.
* The `audit_events` table records who joined, left, changed a role, created or used an invite, or changed a setting. It never
  records amounts or descriptions.

## AI is off until an owner turns it on
With AI helpers off (the default for every new budget) nothing leaves the server; reviews, forecast notes and bank-message
reading use built-in rules. With them on, for **every member's** requests in that budget:

| Level (`INSIGHTS_DETAIL`, set by the operator) | Sent to Gemini |
|---|---|
| `totals` (default) | Category totals and numbers computed by the bot. No descriptions, no names. |
| `patterns` | Also patterns found locally and labels that repeat three or more times. Never one-off descriptions. |
| `full` | Also the period's entries with descriptions and dates. Descriptions can contain other people's names. |

Other AI uses: a bank message pasted into the chat (card-number-like digits are hidden first), text pasted into `/bulk`, and the
numbers behind `/forecast notes`. `/insights privacy` shows the current level. On a free Gemini key Google may use submitted
content to improve its products. Use a key from a project without Cloud Billing, and set `AI_GLOBAL_MAX_CALLS_PER_DAY` so a
crowd cannot use up the quota.

## Access control and secrets
Sign-up is `open`, `invite` or `closed` (`SIGNUP_MODE`). Invite and link codes are random, stored only as hashes, expire, work
once and are rate limited. Keep tokens, the database URL and backups out of git and away from public logs. See
[SECURITY.md](../SECURITY.md).
