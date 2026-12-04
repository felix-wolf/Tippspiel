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

Also add the production browser settings as individual environment secrets:
`VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`,
`VITE_FIREBASE_STORAGE_BUCKET`, `VITE_FIREBASE_MESSAGING_SENDER_ID`,
`VITE_FIREBASE_APP_ID`, and `VITE_FIREBASE_MEASUREMENT_ID`. Use the same values
from the `.env` file on the machine where `deploy_frontend_remotely.sh` previously
built the app. `VITE_APP_VERSION` is optional. These values are public in the
compiled website; never put server addresses or backend credentials in them.
Only the production build step receives these settings. The SSH step separately
receives the connection secrets listed in the table.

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

The workflow has reached the server in production testing; a successful complete
deployment still needs validation.
It deliberately reuses the existing single-server layout. Before enabling it:

1. Use the existing service account and checkout. The checked-in systemd unit
   currently assumes `/home/felix/tippspiel` and user `felix`; `DEPLOY_REPO_PATH`
   must match that layout unless the unit is separately adjusted.
2. Ensure Python 3.11, uv, Git, curl, tar, flock, and systemd are
   installed. Tools must be accessible in a noninteractive shell; the scripts add
   `$HOME/.local/bin` to PATH. Frontend compilation runs on GitHub's runner, so
   the server needs no Node.js, npm, or frontend build configuration.
3. Ensure the account can fetch `origin` without prompting. For a private repo,
   use a separate **read-only repository deploy key** on the server. This is
   distinct from the key GitHub uses to connect to the server.
4. Keep `/etc/tippspiel/backend.env` on the server, readable by the service account
   and protected from other users. Use trusted, shell-compatible `KEY=value`
   assignments. Set `TIPPSPIEL_DB_PATH` to the **absolute path of the existing
   production database**. Keep signing keys, password salt, task token, and
   Firebase Admin credentials server-side. Do not rotate the password salt.
5. Configure the `VITE_*` GitHub environment secrets above. The production
   frontend is built on the runner and transferred as finished files, following
   the same approach as `deploy_frontend_remotely.sh`. API calls use same-origin
   `/api` URLs. No frontend `.env` file is required on the server.
6. Give the deployment account ownership of the frontend release directory and
   passwordless access to backend stop/start as described below. Keep service and
   cron definitions owned by root and update them separately as an administrator.
7. Configure the web server to serve `/var/www/tippspiel/current` after the first
   successful deployment creates that symlink, as described below.
   Remove unrelated **tracked/untracked, non-ignored** checkout changes after
   reviewing them. The workflow refuses to overwrite a dirty checkout.
8. Configure the secrets and server before merging the workflow into `main`.
   Alternatively, disable Actions initially and enable it when setup is ready.
   Run the first deployment while you can inspect the server and recover it.

## One-time directory and service permissions

Use the same non-root account as `SSH_USER`. For the existing host, reuse the
account and paths in the installed backend service. The administrator owns the
systemd unit and cron definitions; deployments no longer overwrite them or run
`daemon-reload`. If those definitions need an update, review and install that
change separately as an administrator. The service must run application code as
an unprivileged user, including any pre/post hooks.

On the server, set the account name below to your SSH deployment account:

```bash
deployment_account=deploy
sudo install -d -o "$deployment_account" -g "$(id -gn "$deployment_account")" -m 755 /var/www/tippspiel /var/www/tippspiel/releases
```

This changes ownership only of the application-specific directories. Keep
`/var/www` owned by the administrator. The checkout, virtualenv, database, and
SQLite database directory must also be writable by the deployment account, with
access coordinated with the existing service account. Keep backend credentials
restricted to those accounts. `TIPPSPIEL_WEB_ROOT` in the server backend environment
can override `/var/www/tippspiel` if a different release directory is needed.

Use `command -v systemctl` to confirm its path. Open a dedicated sudoers file:

```bash
sudo visudo -f /etc/sudoers.d/tippspiel-deploy
```

Add exactly these command forms, replacing `deploy` with your SSH account and
adjusting the systemctl path if necessary:

```sudoers
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl stop tippspiel_backend
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl start tippspiel_backend
```

No wildcard arguments or recent sudo regex support are needed. Sudo limits
passwordless access to these commands and arguments; see the
[sudoers manual](https://www.sudo.ws/docs/man/1.9.14/sudoers.man.pdf).
If you already installed the earlier generated policy at
`/etc/sudoers.d/99-tippspiel-deploy`, edit that file instead and replace its broader
rules with the two lines above. Do not retain both policies.

Validate the configuration and test authorization without restarting the app:

```bash
sudo visudo -c
sudo -k
sudo -n -l -- /usr/bin/systemctl stop tippspiel_backend
sudo -n -l -- /usr/bin/systemctl start tippspiel_backend
```

Your administrator password is used only during this one-time setup. It never
belongs in GitHub secrets. Runtime service status checks use unprivileged
`systemctl is-active`; there is no `sudo true` check.

## Switch the frontend document root

The existing website can keep serving `/var/www/tippspiel` while you run the
first successful deployment. That run creates a complete release under
`/var/www/tippspiel/releases/` and the relative symlink `current`. It preserves
old hashed assets from the existing static directory for already-open clients.

After that run succeeds, change the existing web-server document root to
`/var/www/tippspiel/current`. If using nginx, the server block's setting becomes:

```nginx
root /var/www/tippspiel/current;
```

Keep the existing `/api` reverse-proxy settings. Validate and reload the web
server configuration as an administrator (for nginx, `sudo nginx -t` followed by
`sudo systemctl reload nginx`). Verify the public site after switching. The
first deployment does not change this root setting automatically; until you
switch it, the old frontend remains public. Later deployments update `current`
atomically and need no web-server reload.

## Deployment behavior and privacy

The test jobs receive no production secrets. The deployment job receives browser
settings only in its production build step and connection secrets only in its
SSH step. Actions are pinned to commit SHAs and the GitHub token has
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

After tests pass, the deployment job installs frontend dependencies from the
lockfile and builds the production frontend with its environment settings. The
bundle contains Vite output, the service worker, and notification icons. It is
streamed over verified SSH to `.git/frontend-builds/<commit>.tar.gz`; no separate
GitHub artifact is published. The server extracts it without root privileges and
checks required files before changing dependencies or stopping the backend.

The server installs backend dependencies from the lockfile. It stages the
frontend bundle, stops the backend, backs up SQLite using SQLite's backup
API, applies migrations with the production environment, and starts the backend.
After `/api/status` responds successfully and systemd reports an active service,
it atomically switches the frontend `current` symlink. The previous release and
old hashed assets are retained. The only privileged runtime operations are
backend stop/start; file publication runs as the deployment account.

This is an in-place backend deployment with a maintenance window, not an atomic
release or zero-downtime rollout. Frontend publication uses an atomic symlink
rename within the release directory.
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
Retries of the same commit append to the same log. A log ending immediately after
`HEAD is now at ...` on older versions can indicate a silent preflight failure.
Preflight reports relative/missing database paths, missing or incomplete frontend
bundles, unavailable tools, and failed sudo checks without printing setting values.
`.git/previous-production-commit` records the previous checkout, and
`.git/database-backups/` contains pre-migration SQLite snapshots. Restrict access
to the checkout account. Retained backups, logs, uploaded frontend bundles, staged
directories from failures, and previous frontend releases need a
disk-space/retention policy. Database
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
restart and verify the backend. Service/cron definitions remain administrator-managed.
If needed, repoint `current` to a retained frontend release using a temporary
symlink and an atomic rename. Assess backend/frontend compatibility first. Use a supervised restore drill to validate this procedure before relying
on it for public-launch recovery.

The old deployment scripts remain available for existing manual workflows;
GitHub Actions uses `scripts/deploy_production.sh` instead.
