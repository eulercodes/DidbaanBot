# Architecture

Didbaan 4 is built in three layers. The middle one never learns which chat app it is talking to, and the outer ones never
learn what a budget is.

```mermaid
flowchart TB
    subgraph Adapters["didbaan/adapters  (one per chat app)"]
        TG[telegram.py]
        BL[bale.py - experimental]
        ME[memory.py / console.py - tests and terminal]
    end
    subgraph Engine["didbaan/engine  (platform neutral)"]
        RT[router.py] --> SC[screens, flows, workspaces, bulk, AI screens]
        JB[jobs.py scheduler]
    end
    subgraph Core["data and rules"]
        ST[store.py WorkspaceStore] 
        AC[accounts.py users, memberships, invites]
        RP[reports / forecast / insights / charts / views]
    end
    DB[(SQLite or PostgreSQL)]
    TG & BL & ME -->|Incoming| Engine
    Engine -->|actions: Show, Send, Photo ...| TG & BL & ME
    SC --> ST & AC & RP
    JB --> ST & AC
    ST & AC --> DB
    SC -.->|only if an owner switched AI on| GM[Gemini]
```

## Ports and adapters

An **adapter** turns what a chat app sends into an `Incoming` (text, command, button tap, file) and calls
`Engine.handle`. The engine answers with a list of **actions** (`Show`, `Send`, `Photo`, `Document`, `DeleteSource`,
`Strip`, `RefreshMenu` ...) which the adapter carries out. Nothing else crosses the line (`engine/types.py`).

* Text is written once, in a tiny HTML dialect (`b i u code pre blockquote`). Telegram gets it as is, Bale as Markdown,
  other adapters as plain text (`adapters/render.py`).
* The **panel** (one message that is edited as you tap through screens) and the live menu card are handled once, in
  `adapters/base.py`; where they are is remembered in the person's `identities.meta`, so it survives a restart.
* A platform describes itself with `Caps` (markup, buttons, width ruler, size limits). The engine only asks the ruler flag.
* Adding another chat app means writing the dozen small primitives of `PanelAdapter` (`_send`, `_edit`, `_delete`, ...) plus the
  update loop. `memory.py` is the smallest complete example and is what the tests use.

## Multi-tenancy

| Table | Meaning |
|---|---|
| `users` | a person; settings (width, reminder switches); the budget they are working in |
| `identities` | one chat account on one platform, `(platform, external_id)` unique; one person can have several |
| `workspaces` | a **budget**: the unit of privacy; kind (personal, couple, family, business), currency, time zone |
| `memberships` | `(user, workspace, role)`; roles `viewer < editor < owner`; a budget keeps at least one owner |
| `invites`, `link_codes` | short random codes, stored as SHA-256 hashes, with expiry and use counts |
| `categories`, `budgets`, `debts`, `goals`, `bills`, `transactions` | the money data, every row carries `workspace_id` |
| `sessions` | where a person is in a form (JSON), so any process can serve the next message |
| `kv`, `audit_events` | rate-limit marks and global counters; who changed members or settings (no amounts) |

The privacy rule is one sentence: **budget data is only reached through `WorkspaceStore(db, workspace_id)`**, which adds the
workspace id to every query and refuses ids of other workspaces' rows (`tests/test_store.py::test_workspaces_are_isolated`).
Which workspace a person may use comes from their membership (`Accounts.current`), and the engine checks the role before
every write: `Ctx.need("editor" | "owner")`, also for buttons that are not on screen (`tests/test_sharing.py`).

## Stateless handlers

`Engine.handle` loads the person's session from the database, handles one event, saves the session. Forms keep tuples, sets
and `Counter`s (`engine/codec.py` writes them with tags), so nothing is lost between steps and a restart in the middle of
a form is harmless (`test_flow_survives_a_restart_of_the_bot`). Only a bulk-update upload (megabytes) stays in memory.
A per-person lock keeps two quick messages from racing.

## Jobs

`jobs.Scheduler.tick()` runs once a minute. For each budget it uses the budget's own time zone, claims a job by writing
the date into the budget's state (so a restart or second process never sends it twice), and sends through
the recipients' most recently used chat. Reminders, the evening nudge, scheduled reviews, the month roll-over (bills' Paid flags),
the midnight refresh of the live menu, and notices for other people (somebody joined, a budget was deleted).

## Data and numbers

* Money is signed: income positive, everything else negative (as in the old sheet). Dates are real dates, shown as Jalali.
* `WorkspaceStore.snapshot()` reads once and hands out plain dicts; `reports.py`, `forecast.py`, `insights.py`, `charts.py` and
  `views.py` are pure functions of that snapshot, so they are fast and need no database in tests.
* A multi-step change (an entry plus the debt balance it moves) is one transaction; a bulk update is one transaction.
* Charts are drawn by a short-lived child process (`python -m didbaan.charts`), JSON in, PNG out, cached; matplotlib never
  stays in the bot's memory.
* Gemini only writes prose from numbers the bot computed, only for budgets whose owner opted in, with per-budget daily caps
  and one global daily cap.

## Schema changes

Alembic migrations live in `didbaan/migrations/versions` and run automatically at start (`Database.upgrade`).
`tests/test_migrations.py` compares the migrated schema with the models on SQLite and PostgreSQL, so they cannot drift.

## Testing

`pytest` needs no network. The default run uses SQLite; with `TEST_DATABASE_URL` every database test runs on PostgreSQL too
(CI does both). `tests/chat.py` plus `adapters/memory.py` let a test play several people at once. Telegram and Bale are
tested against stand-ins for their HTTP APIs.
