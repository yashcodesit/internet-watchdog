# Single-host deployment and recovery

Use [compose.production.yaml](../compose.production.yaml) with Docker Compose
2.24 or later and Linux containers. The development compose file stays
separate. Run commands from the repository root. The examples use PowerShell.
Keep this project name stable so the same named volumes are mounted on restart.

## Prepare an isolated installation

Copy [the environment template](../deploy/production.example) to
`.env.production`. Generate two different random passwords of at least
32 bytes in a password manager. Use hex strings for simple environment
file parsing. Fill in `WATCHDOG_ADMIN_PASSWORD` for PostgreSQL bootstrap
and `WATCHDOG_DB_PASSWORD` for the application role. Store both securely.
Keep real credentials and backups outside shared or synced directories,
restrict access to the deployment operator and use an absolute private
path for `WATCHDOG_BACKUPS`. The example backup directory is for rehearsal.
Use a unique `WATCHDOG_TAG` per release and retain the prior images.

The first boot creates a database named `watchdog`. Keep that name until a
restore. Startup scripts run only on an empty PostgreSQL volume. Editing
passwords in the file alone does not rotate an existing database role.
Check for conflicting shell environment variables before running Compose.
Avoid printing expanded configuration containing credentials.

```powershell
function Invoke-WatchdogStack {
    docker compose --env-file .env.production -f compose.production.yaml @args
    if ($LASTEXITCODE) { throw 'Watchdog Compose command failed' }
}
Invoke-WatchdogStack config --quiet
Invoke-WatchdogStack build migrate web
Invoke-WatchdogStack up -d --wait
Invoke-WatchdogStack ps -a
Invoke-WatchdogStack exec -T api python -m alembic check
```

The migration service builds the backend image used by all Python services.
It should exit with status zero. The API waits for migrations and listens
only on a Unix socket shared with Caddy. Keep forwarded-header trust limited
to this socket. Do not add a TCP listener with the same trust setting.
The database runs on an internal network. The application role owns its
database but cannot create roles or databases. One worker polls enabled
sources. Use one API instance because request limits are process-local.

## HTTPS

The defaults publish HTTP and HTTPS on loopback ports 80 and 443.
Caddy creates a local CA for localhost. To exercise a disposable
installation, run the following **only on a fresh local rehearsal**.
The script creates a temporary-purpose account that remains in that database.
It verifies the redirect, built app, readiness, sign-in, secure cookie,
cross-origin rejection and logout. The CA is trusted only by this script.

```powershell
Invoke-WatchdogStack cp web:/data/caddy/pki/authorities/local/root.crt ./rehearsal-ca.pem
backend\.venv\Scripts\python.exe deploy/check_https.py rehearsal-ca.pem
```

For a separately approved public deployment, set `WATCHDOG_HOST` to the
DNS hostname without a scheme or path and set `WATCHDOG_BIND` to the desired
interface. Point DNS at the server and allow TCP 80 and 443. Use the default
ports. Caddy manages certificates in its persistent data volume. Check
the certificate and `https://your-host/api/health/ready` from outside the
network before inviting users. Keep the database and API unpublished.
See [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https).

## Delivery

Delivery is opt-in to prevent accidental messages during rehearsals and
recovery. Put SMTP host, port, sender, username and password in the file
named by `WATCHDOG_PROVIDERS`. Use a STARTTLS-capable SMTP service.
Telegram credentials are optional. See the provider names in
[.env.example](../.env.example). Keep database settings out of this file.
After reviewing pending deliveries, run
`Invoke-WatchdogStack --profile alerts up -d --wait`. Recreate the API
and delivery containers after credential changes. A delivery retry can
duplicate an email if the sender crashed after provider acceptance.

## Back up and verify

The backup service takes a PostgreSQL custom-format dump on startup and
then sleeps 24 hours between runs. Each completed archive has a matching
`.sha256` file. Ignore partial files and archives without a checksum.
Before upgrades, stop application writers and take another snapshot.

```powershell
Invoke-WatchdogStack --profile alerts stop web api worker delivery
Invoke-WatchdogStack exec -T backup sh /ops/backup.sh once
Invoke-WatchdogStack logs --tail 5 backup
```

Record the filename printed by the manual command. Copy the archive and
checksum to encrypted, access-controlled off-host storage. They contain
account data, session records and notification destinations. Store the
release identifier, configuration and credentials separately. Monitor
backup age, failure logs and disk space. No archives are auto-deleted.
Set a retention policy and verify off-host copies before pruning. A
checksum detects corruption but cannot authenticate an untrusted dump.
Regularly rehearse a full restore from a trusted copy.

## Restore and roll back

Keep application writers stopped. On a replacement host, build the matching
release and start just `Invoke-WatchdogStack up -d --wait db` to initialize
roles. Put the trusted dump and checksum in the backup directory. The
database mounts this directory read-only. Replace both example names below.

```powershell
$archive = 'watchdog-YYYYMMDDTHHMMSSZ-container.dump'
$target = 'restore_drill_01'
Invoke-WatchdogStack exec -T db sh /ops/restore.sh $archive $target
Invoke-WatchdogStack run --rm --no-deps -e "POSTGRES_DB=$target" migrate python -m alembic check
Invoke-WatchdogStack exec -T db psql -U watchdog -d $target -c 'SELECT status, count(*) FROM watches GROUP BY status'
Invoke-WatchdogStack exec -T db psql -U watchdog -d $target -c 'SELECT status, count(*) FROM notification_outbox GROUP BY status'
```

The script checks the digest, inspects the archive, creates a **new**
database with a `restore_` prefix, and runs a transactional
[pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html).
Existing targets are refused. A failed restore may leave an empty target.
Investigate errors and retry with another name. Compare migration revision,
counts, watch definitions, source links and pending messages with known
records. Never point a running instance at an unverified copy.

For a real cutover, invalidate restored sessions and outstanding verification
challenges on the verified replacement only. Review queued notifications for
duplicates. Change `WATCHDOG_DATABASE` to the verified target, run
`Invoke-WatchdogStack up -d --wait` and check readiness, login and watch
history. Re-enable the alerts profile separately. The new backup container
will use the selected database. For rollback, stop writers again, revert
the database name and image tag, and start the previous release. Reconcile
writes made since cutover before switching. Preserve both databases and
all volumes until recovery is confirmed.

## Local rehearsal results

On 18 December 2026 a separate loopback stack built both images, initialized
PostgreSQL, ran migrations through 0005 and passed the HTTPS test. A manual
dump restored one paused test watch into a new database. Its owner link,
watch ID, status, keyword and source were checked through a joined query.
Schema comparison passed. Reusing the target was refused and HTTPS readiness
passed after an API restart. No public DNS, external delivery or off-host
storage was configured.
