# Contributing

Thanks for helping! Bug reports, docs fixes and features are all welcome.

## Quick loop
```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt -r requirements-dev.txt
make test lint
```
Tests need no network, no Telegram and no Google account: they run on a demo snapshot generated from the template.

## Before you open a pull request
* Open an issue first for anything big, so we agree on the approach.
* Add or update a test (`tests/`). Bug fixes need a regression test.
* `make lint test` must pass (CI runs the same on Python 3.10, 3.12 and 3.13).
* **Python 3.10 compatible**: no backslashes or reused quote characters inside f-string expressions.
* Update docs and `CHANGELOG.md` (under *Unreleased*) when behaviour changes.
* If you change the sheet template, keep its 13 named ranges and the header labels the bot relies on
  (see [docs/SHEET_TEMPLATE.md](docs/SHEET_TEMPLATE.md)). Edit the `.xlsx` with a tool that keeps charts; openpyxl does not.
* Never include real financial data, tokens or keys in issues, tests or screenshots. `python scripts/make_screenshots.py`
  makes pictures from demo data.

## Style
`ruff` enforces syntax, pyflakes and import order. Prefer small pure functions on the snapshot (see `reports.py`) so they
are easy to test.

## Commit messages
Short imperative subject ("Match budget rows to categories"), details in the body if needed.
