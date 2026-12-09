#!/usr/bin/env bash
# One-shot repository configuration with the GitHub CLI (https://cli.github.com, run `gh auth login` first).
# Usage: scripts/github-setup.sh OWNER/DidbaanBot
# What it does: description, topics, features, merge settings, secret scanning, branch protection for main.
# What it cannot do: upload the social preview image (GitHub has no API for it): Settings > General > Social preview.
set -euo pipefail
repo="${1:?usage: $0 OWNER/REPO}"

desc="Telegram budget bot that uses your own Google Sheet as the database: log expenses in seconds, Jalali (Persian) calendar, debts & goals, dashboards, month-end forecasts and optional Gemini coaching. Self-hosted, tiny footprint."

gh repo edit "$repo" \
  --description "$desc" \
  --enable-issues \
  --enable-discussions \
  --enable-wiki=false \
  --enable-projects=false \
  --delete-branch-on-merge \
  --enable-squash-merge \
  --enable-merge-commit=false \
  --enable-rebase-merge=false \
  --add-topic telegram-bot --add-topic budget-tracker --add-topic personal-finance --add-topic expense-tracker \
  --add-topic google-sheets --add-topic gspread --add-topic python-telegram-bot --add-topic jalali \
  --add-topic persian --add-topic self-hosted --add-topic gemini --add-topic matplotlib \
  --add-topic budgeting --add-topic forecasting --add-topic python

# secret scanning + push protection (free on public repositories)
gh api -X PATCH "repos/$repo" \
  -f 'security_and_analysis[secret_scanning][status]=enabled' \
  -f 'security_and_analysis[secret_scanning_push_protection][status]=enabled' >/dev/null || \
  echo "note: could not enable secret scanning (private repo without GitHub Advanced Security?)"

# Dependabot alerts and automatic security fixes
gh api -X PUT "repos/$repo/vulnerability-alerts" >/dev/null || true
gh api -X PUT "repos/$repo/automated-security-fixes" >/dev/null || true

# branch protection: PRs need the CI jobs to pass (run once CI has run at least once so the names exist)
gh api -X PUT "repos/$repo/branches/main/protection" --input - >/dev/null <<JSON || echo "note: branch protection not set (push to main first, or check permissions)"
{
  "required_status_checks": { "strict": true, "contexts": ["lint", "test (py3.10)", "test (py3.12)", "test (py3.13)", "docker build", "secret scan"] },
  "enforce_admins": false,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON

echo "Done. Upload assets/social-preview.png manually: https://github.com/$repo/settings (Social preview)."
