#!/usr/bin/env bash
set -euo pipefail
set +x
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# These are browser-visible settings. Server credentials never belong here.
for name in VITE_FIREBASE_API_KEY VITE_FIREBASE_AUTH_DOMAIN \
  VITE_FIREBASE_PROJECT_ID VITE_FIREBASE_STORAGE_BUCKET \
  VITE_FIREBASE_MESSAGING_SENDER_ID VITE_FIREBASE_APP_ID \
  VITE_FIREBASE_MEASUREMENT_ID; do
  if [[ -z "${!name:-}" ]]; then
    printf 'Missing production frontend setting: %s\n' "$name" >&2
    exit 1
  fi
done
: "${RUNNER_TEMP:?RUNNER_TEMP is required}"
(cd frontend && npm run build)
cp frontend/firebase-messaging-sw.js frontend/dist/
mkdir -p frontend/dist/assets
cp frontend/src/assets/icons/icon-{192x192,512x512}.png frontend/dist/assets/
COPYFILE_DISABLE=1 tar -czf "$RUNNER_TEMP/frontend.tar.gz" -C frontend/dist .
echo 'Production frontend bundle prepared.'
