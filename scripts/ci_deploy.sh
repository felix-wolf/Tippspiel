#!/usr/bin/env bash
set -euo pipefail
# Never enable shell tracing here: this process handles production secrets.
set +x
umask 077

for name in SSH_HOST SSH_USER SSH_PRIVATE_KEY SSH_KNOWN_HOSTS DEPLOY_REPO_PATH GITHUB_SHA; do
  if [[ -z "${!name:-}" ]]; then
    printf 'Missing required deployment setting: %s\n' "$name" >&2
    exit 1
  fi
done
SSH_PORT="${SSH_PORT:-22}"
# Keep SSH configuration and remote shell arguments free of injected directives.
if [[ ! "$SSH_HOST" =~ ^[a-zA-Z0-9][a-zA-Z0-9.:-]*$ ||
      ! "$SSH_USER" =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ ||
      ! "$SSH_PORT" =~ ^[0-9]{1,5}$ ||
      ! "$DEPLOY_REPO_PATH" =~ ^/[a-zA-Z0-9_./-]+$ ||
      ! "$GITHUB_SHA" =~ ^[a-f0-9]{40}$ ]]; then
  echo 'Invalid deployment configuration; values have been withheld.' >&2
  exit 1
fi

private_dir="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/tippspiel-deploy.XXXXXX")"
trap 'rm -rf -- "$private_dir"' EXIT
printf '%s\n' "$SSH_PRIVATE_KEY" > "$private_dir/key"
printf '%s\n' "$SSH_KNOWN_HOSTS" > "$private_dir/known_hosts"
cat > "$private_dir/config" <<EOF
Host production
  HostName $SSH_HOST
  User $SSH_USER
  Port $SSH_PORT
  IdentityFile $private_dir/key
  UserKnownHostsFile $private_dir/known_hosts
  StrictHostKeyChecking yes
  BatchMode yes
  IdentitiesOnly yes
  ForwardAgent no
  ConnectTimeout 20
  ServerAliveInterval 15
  ServerAliveCountMax 3
  LogLevel ERROR
EOF

# Even SSH error messages can disclose the address. Do not print or upload this log.
# Application/deployment diagnostics remain on the server.
if ssh -F "$private_dir/config" production \
  "bash -s -- '$DEPLOY_REPO_PATH' '$GITHUB_SHA'" \
  > "$private_dir/output" 2>&1 <<'REMOTE'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
cd "$1"
exec 9>.git/production-deploy.lock
flock -n 9
umask 077
mkdir -p .git/deployment-logs
exec >>".git/deployment-logs/$2.log" 2>&1
if [[ -n "$(git status --porcelain)" ]]; then
  echo 'Refusing to overwrite server checkout changes.'
  exit 1
fi
git fetch --no-tags origin main
if [[ "$(git rev-parse FETCH_HEAD)" != "$2" ]]; then
  echo 'Skipping outdated deployment: main has advanced.'
  exit 1
fi
git rev-parse HEAD > .git/previous-production-commit
git checkout --detach "$2"
exec bash scripts/deploy_production.sh
REMOTE
then
  echo 'Production deployment completed.'
else
  echo 'Production deployment failed. Connection details withheld; inspect the server deployment log.' >&2
  exit 1
fi
