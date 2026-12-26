# Hosted Internet Watchdog

Vercel serves the Vite build and mounts FastAPI under `/api`. Supabase
hosts PostgreSQL in Mumbai. The app role uses the private `watchdog`
schema with `search_path=watchdog,pg_catalog`. Run migrations separately
as the schema owner. Keep the schema outside the public Data API.

## Release from the repository root

The repository root is not the deployment bundle. The root `vercel.json`
disables automatic Git builds because they omit the API and built frontend.
Only deploy the directory produced by `package.py`. Its separate configuration
mounts the API and applies the security headers. After a rollback, verify the
production alias points at the intended release before declaring success.

Build the frontend first. Stage a new directory for each release so local
configuration, backups and development files stay off the server.

```powershell
npm.cmd --prefix frontend run build
if ($LASTEXITCODE) { throw "Frontend build failed" }
$stage = backend\.venv\Scripts\python.exe deploy/vercel/package.py
if ($LASTEXITCODE) { throw "Packaging failed" }
Push-Location -LiteralPath $stage
try {
    vercel.cmd link --project internet-watchdog
    if ($LASTEXITCODE) { throw "Project link failed" }
    vercel.cmd deploy --prod
} finally {
    Pop-Location
}
```

Use the existing project's production variables `POSTGRES_HOST`,
`POSTGRES_PORT` (5432), `POSTGRES_DB`, `POSTGRES_USER` (session pooler
role with project suffix), `POSTGRES_PASSWORD` and `WATCHDOG_POLL_KEY`.
Keep credentials in sensitive variables. Match the scheduler key to
`watchdog_poll` in Supabase Vault. The bundled public certificate comes
from [Supabase](https://supabase-downloads.s3-ap-southeast-1.amazonaws.com/prod/ssl/prod-ca-2021.crt).

## Operating checks

Verify `/api/health/ready` and sign in. Supabase Cron job `watchdog-poll`
checks for due or expired jobs each minute and uses pg_net to POST to
`/api/internal/poll` with the Vault bearer token. Update the destination
before relinquishing or changing the domain. Inspect cron.job_run_details
and net._http_response for failures. Each call starts at most ten checks
and stops starting new checks after 30 seconds. The function limit is 60
seconds. Check the queue for delays as traffic grows.

The dashboard inbox reads account-owned events independently of external
delivery. The hosted function also processes up to five queued deliveries
per invocation when a provider is configured. The [scheduler SQL](schedule.sql)
wakes the function for due retries even when there is no website check due.
Apply it as the scheduler owner only after confirming the domain and Vault key.
No external provider is enabled in the current release. SMTP requires
verification and a working STARTTLS sender. Telegram linking requires
the separate bot listener.

## Email and account recovery

Set `SMTP_HOST`, `SMTP_PORT` (typically 587), `SMTP_FROM`, `SMTP_USERNAME`
and `SMTP_PASSWORD` in Vercel Production and deploy a fresh staged build.
Use a verified sender and an authenticated STARTTLS endpoint. Keep credentials
out of Git and test with an operator-controlled mailbox. Verify the address
under notification settings, trigger one test alert, and confirm receipt.
Sign out and select **Forgot password?**. Check the code and confirmation
messages, the old session's rejection, and sign-in with the new password.

Recovery goes to the account address regardless of alert preferences. Codes
expire in ten minutes. Wait a minute before requesting a replacement. Only
the latest code works. Without SMTP the request returns 503 and in-app alerts
remain available. Recovery messages are sent once. Queued monitor alerts
have separate retry handling.

The production availability workflow probes the public page, liveness and
database readiness twice hourly. Enable GitHub Actions failure notifications
for the repository. The weekly CI restore drill uses synthetic data. Review
Supabase backup retention and test an actual backup in a separate authorized
environment before relying on production recovery.
