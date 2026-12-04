#!/usr/bin/env bash
set -euo pipefail
set +x
export PATH="$HOME/.local/bin:$PATH"
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_dir"

# This file is operator-managed, never copied from CI or committed to Git.
# It must use shell-compatible KEY=value assignments (as notification_request.sh expects).
preflight_fail() {
  printf 'Deployment preflight failed: %s\n' "$1" >&2
  exit 1
}
set -a
source /etc/tippspiel/backend.env
set +a
: "${TIPPSPIEL_SECRET_KEY:?Missing backend secret key}"
: "${TIPPSPIEL_PASSWORD_SALT:?Missing password salt}"
: "${TIPPSPIEL_DB_PATH:?Set an absolute production database path}"
[[ "$TIPPSPIEL_DB_PATH" == /* ]] ||
  preflight_fail 'TIPPSPIEL_DB_PATH must be an absolute path in the server backend environment.'
[[ -f "$TIPPSPIEL_DB_PATH" ]] ||
  preflight_fail 'Production database does not exist at TIPPSPIEL_DB_PATH. Point it to the existing database; do not create an empty replacement.'
[[ -r "$TIPPSPIEL_DB_PATH" && -w "$TIPPSPIEL_DB_PATH" && -w "$(dirname "$TIPPSPIEL_DB_PATH")" ]] ||
  preflight_fail 'Production database and its directory need read/write access for the deployment account.'
frontend_archive="${1:-}"
[[ -r "$frontend_archive" && -f "$frontend_archive" ]] ||
  preflight_fail 'Missing uploaded frontend bundle. Run the deployment through GitHub Actions.'
web_root="${TIPPSPIEL_WEB_ROOT:-/var/www/tippspiel}"
[[ "$web_root" == /* && -d "$web_root" && -w "$web_root" && -x "$web_root" ]] ||
  preflight_fail 'Frontend release directory must exist and be writable by the deployment account. See DEPLOYMENT.md.'
[[ ! -e "$web_root/current" || -L "$web_root/current" ]] ||
  preflight_fail 'Frontend current path must be a symlink, not an existing file or directory.'
for command in uv curl flock tar systemctl; do
  command -v "$command" >/dev/null ||
    preflight_fail "Required command is unavailable in the deployment shell: $command"
done
mkdir -p .git/frontend-builds
frontend_dir="$(mktemp -d "$repo_dir/.git/frontend-builds/extracted.XXXXXX")"
trap 'rm -rf -- "$frontend_dir"' EXIT
tar -xzf "$frontend_archive" -C "$frontend_dir"
for asset in index.html firebase-messaging-sw.js assets/icon-192x192.png assets/icon-512x512.png; do
  [[ -f "$frontend_dir/$asset" ]] ||
    preflight_fail "Frontend bundle is incomplete: missing $asset"
done
systemctl_path="$(command -v systemctl)"
for action in stop start; do
  sudo -n -l -- "$systemctl_path" "$action" tippspiel_backend >/dev/null 2>&1 ||
    preflight_fail "Passwordless service permission check failed: systemctl $action tippspiel_backend. See DEPLOYMENT.md."
done
echo 'Deployment preflight passed.'

# Prepare backend dependencies before stopping the service. Frontend assets were
# already built on the GitHub runner; this host needs neither npm nor Vite config.
(cd backend && uv sync --frozen)

# Keep old frontend assets for in-flight requests and recovery.
release="$(git rev-parse HEAD)"
mkdir -p "$web_root/releases"
chmod 755 "$web_root/releases"
staged="$(mktemp -d "$web_root/releases/$release.XXXXXX")"
cp -a "$frontend_dir/." "$staged/"
# Keep old hashed assets available to clients with an already-open page.
previous_assets="$web_root/current/assets"
if [[ ! -L "$web_root/current" && -d "$web_root/assets" ]]; then
  previous_assets="$web_root/assets"
fi
if [[ -d "$previous_assets" ]]; then
  cp -an "$previous_assets/." "$staged/assets/"
fi
chmod -R a+rX "$staged"

umask 077
mkdir -p .git/database-backups
backup_path="$repo_dir/.git/database-backups/$(date -u +%Y%m%dT%H%M%SZ)-$release.db"
echo "Deploying $release; previous commit is recorded in .git/previous-production-commit."
sudo -n "$systemctl_path" stop tippspiel_backend

# From this point, failures require operator recovery; do not automatically start
# old code against a potentially migrated schema.
trap 'echo "Deployment interrupted. Inspect this log and the database backup before restarting the backend." >&2' ERR
cd backend
uv run --frozen python - "$backup_path" <<'PY'
import os
import sqlite3
import sys

with sqlite3.connect(os.environ["TIPPSPIEL_DB_PATH"]) as source:
    with sqlite3.connect(sys.argv[1]) as destination:
        source.backup(destination)
PY
uv run --frozen python migrate.py --env prod up
cd "$repo_dir"
sudo -n "$systemctl_path" start tippspiel_backend

healthy=false
for attempt in {1..20}; do
  if curl --silent --fail --max-time 5 http://127.0.0.1:5000/api/status >/dev/null; then
    healthy=true
    break
  fi
  sleep 2
done
[[ "$healthy" == true ]]
"$systemctl_path" is-active --quiet tippspiel_backend

# The web server serves current/. Rename the symlink atomically on Linux.
next_link="$web_root/.current-$release-$$"
ln -s "releases/${staged##*/}" "$next_link"
if ! mv -Tf "$next_link" "$web_root/current"; then
  rm -f -- "$next_link"
  exit 1
fi
trap - ERR
echo 'Deployment and local backend health check succeeded.'
