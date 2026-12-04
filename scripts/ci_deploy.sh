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
if [[ ! -f "${DEPLOY_FRONTEND_ARCHIVE:-}" || ! -r "${DEPLOY_FRONTEND_ARCHIVE:-}" ]]; then
  echo 'Missing frontend bundle. Build the production frontend before deploying.' >&2
  exit 1
fi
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
  "umask 077; cd '$DEPLOY_REPO_PATH' && mkdir -p .git/frontend-builds && cat > '.git/frontend-builds/$GITHUB_SHA.tar.gz'" \
  < "$DEPLOY_FRONTEND_ARCHIVE" > "$private_dir/output" 2>&1 &&
  ssh -F "$private_dir/config" production \
  "bash -s -- '$DEPLOY_REPO_PATH' '$GITHUB_SHA'" \
  >> "$private_dir/output" 2>&1 <<'REMOTE'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
exec 3>&1
printf '%s\n' TIPPSPIEL_DEPLOY_STAGE=checkout >&3
cd "$1"
exec 9>.git/production-deploy.lock
flock -n 9
umask 077
mkdir -p .git/deployment-logs
exec >>".git/deployment-logs/$2.log" 2>&1
printf '%s\n' TIPPSPIEL_DEPLOY_STAGE=repository >&3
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
printf '%s\n' TIPPSPIEL_DEPLOY_STAGE=deployment >&3
exec 3>&-
exec bash scripts/deploy_production.sh ".git/frontend-builds/$2.tar.gz"
REMOTE
then
  echo 'Production deployment completed.'
else
  # Report only fixed messages. Never echo captured lines, even for an unknown
  # stage or error: those can contain addresses, paths, or credentials.
  stage=''
  while IFS= read -r line; do
    case "$line" in
      TIPPSPIEL_DEPLOY_STAGE=checkout) stage=checkout ;;
      TIPPSPIEL_DEPLOY_STAGE=repository) stage=repository ;;
      TIPPSPIEL_DEPLOY_STAGE=deployment) stage=deployment ;;
    esac
  done < "$private_dir/output"
  case "$stage" in
    checkout)
      echo 'Server checkout preparation failed. Check DEPLOY_REPO_PATH, permissions, flock, and concurrent deployments.' >&2 ;;
    repository)
      echo 'Server repository update failed. Inspect the deployment log for checkout changes, origin access, or an outdated workflow commit.' >&2 ;;
    deployment)
      echo 'Server deployment script failed. Inspect the server deployment log for its last error.' >&2 ;;
    '')
      if grep -Eq 'Load key .*:|error in libcrypto|invalid format' "$private_dir/output"; then
        echo 'SSH private key could not be loaded. Check SSH_PRIVATE_KEY contains the complete unencrypted private key.' >&2
      elif grep -Eq 'Host key verification failed|REMOTE HOST IDENTIFICATION HAS CHANGED|No .* host key is known|no matching host key type found' "$private_dir/output"; then
        echo 'SSH host verification failed. Check the verified SSH_KNOWN_HOSTS entry matches SSH_HOST and SSH_PORT.' >&2
      elif grep -Eq 'Permission denied \(|Too many authentication failures' "$private_dir/output"; then
        echo 'SSH authentication failed. Check SSH_USER and install the matching public key in that account’s authorized_keys.' >&2
      elif grep -Eq 'Connection timed out|Connection refused|No route to host|Network is unreachable|Could not resolve hostname' "$private_dir/output"; then
        echo 'SSH connection could not be established. Check SSH_HOST, SSH_PORT, firewall rules, and server availability.' >&2
      else
        echo 'SSH session failed before reporting a deployment stage. Check the SSH connection privately.' >&2
      fi ;;
  esac
  echo 'Production deployment failed. Connection details withheld; inspect the server deployment log.' >&2
  exit 1
fi
