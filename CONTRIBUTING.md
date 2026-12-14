# Contributing

Thanks for helping! Bug reports, docs fixes and features are all welcome.

## Quick loop
```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt -r requirements-dev.txt
make test lint
make console        # talk to the whole bot in your terminal, no chat app needed
```
Tests need no network, no Telegram or Bale account and no Google account. The default run uses SQLite. To run every
database test on PostgreSQL as well:
```bash
createdb didbaan_test        # any empty database
make test-pg PG=postgresql://user:pass@localhost/didbaan_test
```

## How the code is organised
Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first. In short: `didbaan/engine` knows nothing about chat apps,
`didbaan/adapters` knows nothing about budgets, and every query on budget data goes through `didbaan/store.py` with a
workspace id.

## Before you open a pull request
* Open an issue first for anything big, so we agree on the approach.
* Add or update a test (`tests/`). Bug fixes need a regression test. New screens are easiest to test through the
  in-memory chat (`tests/chat.py`, `didbaan/adapters/memory.py`).
* `make lint test` must pass (CI runs the same on Python 3.10, 3.12 and 3.13, on SQLite and PostgreSQL).
* **Python 3.10 compatible**: no backslashes or reused quote characters inside f-string expressions.
* **Schema changes need a migration**: `alembic` revision in `didbaan/migrations/versions`, never an edit of an old one.
  `tests/test_migrations.py` fails when the models and the migrations disagree.
* **Privacy rule**: code that reads or writes budget data takes a `WorkspaceStore` (one workspace). Do not write queries
  on `Transaction`, `Debt` and friends outside `store.py`. Anything that changes data checks the person's role.
* Update docs and `CHANGELOG.md` (under *Unreleased*) when behaviour changes.
* Never include real financial data, tokens or keys in issues, tests or screenshots. `python scripts/make_screenshots.py`
  makes pictures from demo data.

## Style
`ruff` enforces syntax, pyflakes and import order. Prefer small pure functions on the snapshot (see `reports.py`) so they
are easy to test.

## Commit messages
Short imperative subject ("Match budget rows to categories"), details in the body if needed.
