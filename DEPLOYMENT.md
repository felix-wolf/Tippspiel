# Automated production deployment

`.github/workflows/deploy.yml` runs backend tests, frontend tests, and a frontend
build on pull requests and pushes to `main`. Successful pushes to `main` deploy
both components over SSH. Actions also has a **Run workflow** button; select
`main`. Other branches cannot run the deployment job.

In GitLab terms, the workflow is the pipeline, jobs run on GitHub-hosted runners,
and the `production` environment holds protected deployment variables.

## GitHub setup

Create an environment named **production** under repository **Settings →
Environments**. Restrict its deployment branches to `main`. Add these as
**environment secrets**, not repository variables or committed files:

| Secret | Value |
| --- | --- |
| `SSH_HOST` | Server IP address or hostname, without `user@` or protocol |
| `SSH_USER` | SSH account used for deployment |
| `SSH_PORT` | SSH port; optional, defaults to 22 |
| `SSH_PRIVATE_KEY` | Dedicated deployment private key, including its BEGIN/END lines |
| `SSH_KNOWN_HOSTS` | Verified OpenSSH known_hosts entry for this host and port |
| `DEPLOY_REPO_PATH` | Absolute server checkout path, with no spaces or shell characters |

The YAML contains only secret references. Do not paste the values into an issue,
commit, workflow input, or chat. Generate a dedicated deployment key locally,
store its private half directly in the environment secret, and install only its
public half in the server account's `authorized_keys`. Disable agent forwarding,
port forwarding, and PTY allocation for this key, for example with OpenSSH's
`restrict` authorized_keys option. A key used unattended needs no passphrase.

Obtain the server's host key through a trusted channel, such as the provider's
console, and verify its fingerprint. If using `ssh-keyscan` to format the entry,
verify the result independently before saving it. Do not trust a fresh scan in
the workflow. Nonstandard ports need a `[host]:port` known_hosts entry.

Protect `main` and review workflow/deployment-script changes: code allowed to
deploy has access to the deployment key. Enable environment approvals if desired
and supported by your GitHub plan; they add a manual approval before each deploy.

## One-time server preparation

The workflow is ready for configuration, but has not been run against production.
It deliberately reuses the existing single-server layout. Before enabling it:

1. Use the existing service account and checkout. The checked-in systemd unit
   currently assumes `/home/felix/tippspiel` and user `felix`; `DEPLOY_REPO_PATH`
   must match that layout unless the unit is separately adjusted.
2. Ensure Python 3.11, uv, Node.js 22, npm, Git, curl, flock, and systemd are
   installed. Tools must be accessible in a noninteractive shell; the scripts add
   `$HOME/.local/bin` to PATH. An nvm-only interactive setup needs adjustment.
3. Ensure the account can fetch `origin` without prompting. For a private repo,
   use a separate **read-only repository deploy key** on the server. This is
   distinct from the key GitHub uses to connect to the server.
4. Keep `/etc/tippspiel/backend.env` on the server, readable by the service account
   and protected from other users. Use trusted, shell-compatible `KEY=value`
   assignments. Set `TIPPSPIEL_DB_PATH` to the **absolute path of the existing
   production database**. Keep signing keys, password salt, task token, and
   Firebase Admin credentials server-side. Do not rotate the password salt.
5. Put production Vite settings in ignored `frontend/.env.production.local`,
   using `frontend/.env.example` as the list of settings. These browser settings
   are public once built; never include private credentials or a private server
   IP. API calls already use same-origin `/api` URLs.
6. Confirm the deployment account has noninteractive sudo access for the
   installation, service, and web-directory operations in
   `scripts/deploy_production.sh`. The existing scripts already require sudo;
   do not grant blanket passwordless sudo just for CI. Access to replace the
   systemd unit and cron tasks is powerful: use a dedicated account/key and
   review the permissions on the server.
7. Ensure `/var/www` exists and the web server serves `/var/www/tippspiel`.
   Remove unrelated **tracked/untracked, non-ignored** checkout changes after
   reviewing them. The workflow refuses to overwrite a dirty checkout.
8. Configure the secrets and server before merging the workflow into `main`.
   Alternatively, disable Actions initially and enable it when setup is ready.
   Run the first deployment while you can inspect the server and recover it.

## Deployment behavior and privacy

The test jobs receive no production secrets. The deployment job receives secrets
only in its SSH step. Actions are pinned to commit SHAs and the GitHub token has
read-only repository access. SSH uses strict host-key verification, no forwarded
agent, and a dedicated temporary key file. Raw SSH output is discarded and the
temporary files are removed on exit; no deployment logs or production builds are
uploaded as Actions artifacts. Do not enable shell tracing or add steps that
print the environment or private files.

GitHub still processes these secrets on its runner. Log masking is additional
protection, not an absolute guarantee. The public website's DNS may independently
reveal its IP; environment secrets only address exposure through Git and CI.

Deployments are serialized in Actions and locked on the server. The server
fetches `main`, checks that its head equals the tested workflow SHA, and checks
out that exact commit detached. An outdated queued run fails without deploying.
Do not run the old manual deploy scripts concurrently with this workflow.

The server installs from lockfiles and builds with its local frontend settings.
It stages the frontend, stops the backend, backs up SQLite using SQLite's backup
API, applies migrations with the production environment, installs the service
and cron files, and starts the backend. After `/api/status` responds successfully
and systemd reports an active service, it replaces the frontend directory. The
previous frontend and old hashed assets are retained.

This is an in-place backend deployment with a maintenance window, not an atomic
release or zero-downtime rollout. The frontend directory swap has a brief gap.
The local health check does not verify public DNS, TLS, or the reverse proxy.

## Logs and recovery

Actions reports success or a fixed failure category without printing connection
details. Categories distinguish SSH key loading, authentication, host verification,
connectivity, checkout preparation, repository updates, and deployment-script
failures. Only predefined stage names are accepted; raw error text stays private.
SSH authentication/connection failures may produce no server log; inspect your
local SSH connection and host-key configuration privately.

On the server, diagnostics are in `.git/deployment-logs/<commit>.log`. These may
contain sensitive application errors; do not upload them to public issues.
`.git/previous-production-commit` records the previous checkout, and
`.git/database-backups/` contains pre-migration SQLite snapshots. Restrict access
to the checkout account. Retained backups, logs, staged directories from failures,
and previous frontend directories need a disk-space/retention policy. Database
snapshots on the same host do not replace off-host backups or restore drills.

If deployment fails after the backend stops, it may remain stopped or be running
the unsuccessful new version. Automatic code rollback is intentionally absent
because schema changes may be incompatible with the previous code.

For recovery, stop the backend and any other database writers. Inspect the log,
record the failed commit, and take a separate copy of the current database before
restoring anything. Prefer fixing forward. If rollback is needed, assess whether
the migration is backward compatible; otherwise restoring the pre-migration
snapshot loses writes made since that snapshot. With all SQLite connections
closed, restore the chosen snapshot and handle any WAL/SHM sidecars as part of
the restore. Check out the recorded previous commit, sync its dependencies,
restore its service/cron configuration if changed, and restart and verify the
backend. Restore the retained frontend directory to `/var/www/tippspiel` if
needed. Use a supervised restore drill to validate this procedure before relying
on it for public-launch recovery.

The old deployment scripts remain available for existing manual workflows;
GitHub Actions uses `scripts/deploy_production.sh` instead.
