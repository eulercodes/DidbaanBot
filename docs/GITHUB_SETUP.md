# Publishing on GitHub

Everything needed to make the repository look and behave like a finished project.

## 1. Create the repository
Name: **DidbaanBot** (public is recommended; the project has no secrets). Do not add a README, licence or `.gitignore` on
GitHub: they are already here.

```bash
cd DidbaanBot            # badges, clone URLs, image name and CODEOWNERS already point to eulercodes
git init -b main
git add .
git status                                  # read this list once: no .env, no *.json key, no data/
git commit -m "DidbaanBot 4.0.0: shared budgets on a database"
git remote add origin git@github.com:eulercodes/DidbaanBot.git
git push -u origin main
```

The `LICENSE` names Ehsan Asgharzadeh as copyright holder.

## 2. Repository settings (copy-paste)

**Description** (Settings → General, or the gear next to *About*):

> Private shared budgets in Telegram and Bale for one person, a couple, a family or a business: SQLite or PostgreSQL, Jalali calendar, debts & goals, charts, forecasts and optional Gemini coaching. Self-hosted.

**Website:** leave empty (or link the docs).

**Topics:**
`telegram-bot` `bale-bot` `budget-tracker` `personal-finance` `expense-tracker` `family-budget` `multi-tenant` `postgresql` `sqlite` `sqlalchemy` `python-telegram-bot` `jalali`
`jalali` `persian` `self-hosted` `gemini` `matplotlib` `budgeting` `forecasting` `python`

**Social preview:** Settings → General → *Social preview* → upload [`assets/social-preview.png`](../assets/social-preview.png)
(1280 × 640; `assets/social-preview-blue.png` is a lighter alternative). GitHub has no API for this one, so it is the only manual step.

## 3. Automate the rest (optional)
With the [GitHub CLI](https://cli.github.com) logged in (`gh auth login`):

```bash
scripts/github-setup.sh eulercodes/DidbaanBot
```

It sets the description and topics, turns on Issues and Discussions, squash-merge only, secret scanning with push
protection, Dependabot alerts, and branch protection requiring the CI jobs. Run it after the first push has finished CI
once, so the check names exist.

## 4. What the automation does

| Workflow | When | What |
|---|---|---|
| `ci.yml` | every push and pull request | `ruff`, `pytest` on Python 3.10 / 3.12 / 3.13, a Docker build with a smoke test, a `gitleaks` secret scan |
| `codeql.yml` | push, PR, weekly | GitHub's static security analysis for Python |
| `release.yml` | a tag like `v4.0.0` | verifies the tag matches `VERSION`, runs lint and tests, creates a GitHub Release (source zip, notes from `CHANGELOG.md`) and pushes a multi-arch image (`amd64`, `arm64`) to `ghcr.io/eulercodes/didbaan-bot` |
| Dependabot | weekly / monthly | update PRs for pip, GitHub Actions and the Docker base image |

## 5. Making a release
1. Update `VERSION` in `bot/config.py`, `version` in `pyproject.toml`, and move *Unreleased* in `CHANGELOG.md` to the new
   version with a date.
2. `git commit -am "Release 3.1.0" && git tag v3.1.0 && git push origin main v3.1.0`
3. After the workflow finishes, open **Packages** on your profile and set the `didbaan-bot` package to *public* if you
   want others to pull it without logging in.

## 6. Housekeeping
* **Discussions:** enable them (the issue chooser links to them).
* **Labels:** the issue forms use `bug` and `enhancement`, which GitHub creates by default.
* **Never commit real data.** The screenshots come from demo data (`make shots`); the template contains only
  `Example:` rows.
* If a secret ever reaches the repository, rotate it first (see [SECURITY.md](../SECURITY.md)).
