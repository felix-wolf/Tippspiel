#!/usr/bin/env bash
set -euo pipefail
set +x
export PATH="$HOME/.local/bin:$PATH"
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_dir"

# This file is operator-managed, never copied from CI or committed to Git.
# It must use shell-compatible KEY=value assignments (as notification_request.sh expects).
set -a
source /etc/tippspiel/backend.env
set +a
: "${TIPPSPIEL_SECRET_KEY:?Missing backend secret key}"
: "${TIPPSPIEL_PASSWORD_SALT:?Missing password salt}"
: "${TIPPSPIEL_DB_PATH:?Set an absolute production database path}"
[[ "$TIPPSPIEL_DB_PATH" == /* && -f "$TIPPSPIEL_DB_PATH" ]]
[[ -f frontend/.env.production.local ]]
for command in uv npm curl flock; do command -v "$command" >/dev/null; done
sudo -n true

# Prepare dependencies and assets before stopping the backend.
(cd backend && uv sync --frozen)
# Do not pass backend credentials to npm lifecycle scripts or the frontend build.
(
  for name in ${!TIPPSPIEL_@}; do unset "$name"; done
  cd frontend
  npm ci
  npm run build
)
cp frontend/firebase-messaging-sw.js frontend/dist/
mkdir -p frontend/dist/assets
cp frontend/src/assets/icons/icon-{192x192,512x512}.png frontend/dist/assets/

# Keep old frontend assets for in-flight requests and recovery.
release="$(git rev-parse HEAD)"
staged="$(sudo -n mktemp -d /var/www/tippspiel-stage.XXXXXX)"
sudo -n cp -a frontend/dist/. "$staged/"
sudo -n chmod -R a+rX "$staged"

umask 077
mkdir -p .git/database-backups
backup_path="$repo_dir/.git/database-backups/$(date -u +%Y%m%dT%H%M%SZ)-$release.db"
echo "Deploying $release; previous commit is recorded in .git/previous-production-commit."
sudo -n systemctl stop tippspiel_backend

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
sudo -n install -m 644 backend/tippspiel_backend.service /etc/systemd/system/tippspiel_backend.service
sudo -n install -m 644 backend/run_tippspiel_backend /etc/cron.d/run_tippspiel_backend
sudo -n install -m 755 backend/notification_request.sh /etc/tippspiel/notification_request.sh
sudo -n systemctl daemon-reload
sudo -n systemctl start tippspiel_backend

healthy=false
for attempt in {1..20}; do
  if curl --silent --fail --max-time 5 http://127.0.0.1:5000/api/status >/dev/null; then
    healthy=true
    break
  fi
  sleep 2
done
[[ "$healthy" == true ]]
sudo -n systemctl is-active --quiet tippspiel_backend

previous="/var/www/tippspiel-previous-$release-$(date -u +%Y%m%dT%H%M%SZ)"
if [[ -e /var/www/tippspiel ]]; then
  # Include previous hashed assets so already-open clients keep working.
  if [[ -d /var/www/tippspiel/assets ]]; then
    sudo -n cp -an /var/www/tippspiel/assets/. "$staged/assets/"
  fi
  sudo -n mv /var/www/tippspiel "$previous"
fi
if ! sudo -n mv "$staged" /var/www/tippspiel; then
  if [[ -e "$previous" ]]; then sudo -n mv "$previous" /var/www/tippspiel; fi
  exit 1
fi
trap - ERR
echo 'Deployment and local backend health check succeeded.'
