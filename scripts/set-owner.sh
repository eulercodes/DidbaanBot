#!/usr/bin/env bash
# Replace the YOUR_USER placeholder (badges, clone URLs, image names) with your GitHub username or organisation.
# Usage: scripts/set-owner.sh my-github-name
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 GITHUB_USER" >&2; exit 1; }
cd "$(dirname "$0")/.."
user="$1"
files=$(grep -rIl --exclude=set-owner.sh --exclude-dir=.git --exclude-dir=venv --exclude-dir=data 'YOUR_USER' . || true)
[ -n "$files" ] || { echo "nothing to replace"; exit 0; }
# lowercase for container image names, as given elsewhere
echo "$files" | while read -r f; do
  sed -i "s#ghcr.io/YOUR_USER/#ghcr.io/$(echo "$user" | tr 'A-Z' 'a-z')/#g; s#YOUR_USER#$user#g" "$f"
done
echo "Updated: $(echo "$files" | tr '\n' ' ')"
