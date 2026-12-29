# Development progress

Last updated on 2026-12-26. This tracker records current status. The
[master plan](MASTER_PLAN.md) preserves the original v2 roadmap and checklist.

## Stage 0 — Foundation and local setup

- [x] **0A** Initialize Git, write the [README](../README.md), add ignore
  rules, save the master plan, record [architecture decisions](DECISIONS.md)
  and create this tracker.
- [x] **0B** Verify Python, Node.js LTS, Git, Docker and Compose locally
  and record the tested versions.
- [x] **0C** Scaffold FastAPI, React/Vite and PostgreSQL. Add a safe
  `.env.example` and verify local secrets stay out of Git.
- [x] **0D** Add health endpoints, lint and test commands, and CI.

Stage 0 passed the fresh-clone check on 2026-12-14.

## 0A verification

- The repository copy of the master plan matches the supplied file by SHA-256.
- All local Markdown links resolve to tracked files in the initial commit.
- Git ignores `.env`, `backend/.env` and `frontend/.env.local` while allowing
  `.env.example`.

## 0B verification on Windows

These versions were tested on 2026-12-14. They are not minimum requirements.

| Tool | Tested version | Check |
| --- | --- | --- |
| Python | 3.14.5 | `python --version` and `import venv` |
| pip | 26.1.1 | `python -m pip --version` |
| Node.js | 24.16.0 LTS (Krypton) | `node -p "process.version + ' ' + process.release.lts"` |
| npm | 11.7.0 | `npm.cmd --version` |
| Git | 2.52.0.windows.1 | `git --version` |
| Docker client and Linux engine | 29.10.1 | `docker version` returned both versions |
| Docker Compose | 5.8.1 | `docker compose version` and `docker compose ls --quiet` passed |

On this machine the Windows Store alias takes precedence over Python.
In a new PowerShell session, run the following before using Python.
This changes only the current session.

```powershell
$env:Path = "$HOME\AppData\Local\Python\bin;$env:Path"
python --version
python -m pip --version
```

If the Linux engine is offline, run `docker desktop start` and check
that `docker version` reports both client and server versions.

## 0C verification on Windows

- uv created the Python 3.12.13 environment. The locked sync passed.
- The TypeScript check and Vite production build passed.
- The database container stopped cleanly after initial setup. After
  restarting it with Compose, SQLAlchemy queried PostgreSQL 17.12 on
  port 5433 and returned the expected database name and test value.
- FastAPI, the Vite page and the proxied `/api/` request returned HTTP 200.
- Git ignores the local password file, virtual environment, node_modules
  and build output. See the [README](../README.md) for startup commands.

## 0D verification on Windows

Verified commit `42887a0` in a fresh local clone with new credentials,
locked dependencies and a separate PostgreSQL volume on port 55433.

- Ruff, ESLint, TypeScript and the Vite production build passed.
- Four pytest tests passed, including a live PostgreSQL query and a
  simulated outage that returned HTTP 503 without exposing driver details.
- The Vite smoke test loaded the page and fetched API metadata and
  database readiness through the proxy. Both requests returned HTTP 200.
- The [CI workflow](../.github/workflows/ci.yml) runs on pushes and pull
  requests. Hosted execution is unverified because no remote is configured.

## Stage 1 — Core monitoring engine

- [x] **1A** Define the adapter interface and normalized observation schema.
- [x] **1B** Fetch approved URLs with destination checks, time and size
  limits, redirect validation and clear failure results.
- [x] **1C** Parse HTML and RSS from controlled fixtures.
- [x] **1D** Evaluate keyword, text change, numeric threshold and stock rules.
- [x] **1E** Compare baselines, retain evidence, suppress duplicates and
  demonstrate the full flow on fixtures.

### 1A verification

All 16 offline adapter tests passed. They cover successful observations,
missing and malformed inputs, UTC timestamps, unknown stock, exact prices,
content hashing and JSON round trips. Ruff passed. With Docker Desktop
and PostgreSQL running, all 20 backend tests passed.

### 1B verification

All 61 backend tests passed, including 41 fetcher cases. Ruff passed.
The tests replaced DNS and TCP with controlled responses and checked
destination pinning, TLS hostname settings, redirect validation, DNS
changes, timeouts, body limits and HTTP errors. No live source was
contacted. The URL allowlist is empty by default.

### 1C verification

All 77 backend tests passed, including 16 new cases for HTML, RSS and
Atom. The fixtures cover multilingual notices, hidden text, stable hashes,
relative links, missing fields, publication times and malformed input.
Ruff and the locked dependency sync passed. No live source was contacted.

### 1D verification

All 110 backend tests passed, including 33 evaluator tests. Ruff passed.
Coverage includes a keyword appearing in the HTML fixture, reordered feed
items, decimal boundaries, unknown stock, failed checks and invalid rules.

### 1E verification and Stage 1 completion

All 124 backend tests passed, including 14 new monitor and demo cases.
Ruff passed. The [offline demo](../README.md#run-the-offline-monitoring-demo)
produced exactly one event on check 4. The initial page, an unchanged page,
a simulated failure and a repeated match produced none. Tests also verified
rearming, stale checks, feed reordering and deterministic evidence keys.
No reviewed live source was available. The allowlist remains empty.

## Stage 2 — Persistence and watch API

- [x] **2A** Define SQLAlchemy models and Alembic migrations for PostgreSQL.
- [x] **2B** Implement registration, login, logout and ownership checks.
- [x] **2C** Add watch management, previews and the source catalogue.
- [x] **2D** Persist observations, watch state and events across restarts.

### 2A verification

Applied revision `0001` to local PostgreSQL. All 11 application tables
were present and Alembic detected no pending changes. The upgrade,
downgrade and repeat upgrade passed in an isolated schema. Constraints
rejected duplicate events, mismatched sources and cross-user deliveries.
All 127 backend tests and Ruff passed. CI now runs migrations and checks
for schema drift. The monitor still stores its baseline in memory.

### 2B verification

All 141 backend tests passed, including 14 account API cases in isolated
PostgreSQL schemas. They covered credential validation, session rotation,
expiry, logout, independent devices, request origin and header checks,
throttling and owner-only watch lookup through a test endpoint. Ruff,
locked dependency sync and Alembic's schema check passed.

### 2C verification

All 149 backend tests passed, including eight watch API cases in temporary
PostgreSQL schemas. Coverage includes source filtering, configuration-only
preview, create/read/edit/delete, pause and resume, invalid edits, revoked
sources, CSRF protection and cross-account isolation. Ruff and Alembic
checks passed. No live sources were enabled.

### 2D verification and Stage 2 completion

All 155 backend tests passed. A new Python process recovered the saved
watch and baseline from PostgreSQL. Concurrent delivery of the same check
produced one event. Rollback and retry, failed checks, independent rearming,
condition edits and owner-only event history passed. The watch API tests
also verified invalid rule rejection and cross-account isolation. Ruff and
Alembic checks passed. No live source was contacted.

## Stage 3 — Background worker

- [x] **3A** Schedule jobs, claim work and recover expired leases.
- [x] **3B** Share fetches, throttle requests by domain and retry failures.
- [x] **3C** Connect the worker to evaluation, events and the notification outbox.
- [x] **3D** Verify unattended monitoring, recovery and duplicate suppression.

### 3A verification

Applied migration `0002` locally. All 164 backend tests passed, including
nine scheduler cases. Two concurrent workers produced one claim, a locked
row was skipped, and a replacement lease prevented the original worker
from completing the job. Tests also covered watch lifecycle changes,
minimum intervals, source revocation and migration of existing watches.
Ruff and Alembic checks passed. No live worker is running yet.

### 3B verification

Applied migration `0003` locally. All 172 backend tests passed.
Alembic, Ruff lint and formatting checks passed.
Tests with mocked HTTP and local PostgreSQL covered two users sharing
one observation, slower watch intervals, hostname cooldowns across
connections, Retry-After, denial, retry exhaustion and recovery.

### 3C verification

All 179 backend tests passed. Ruff lint, formatting and Alembic checks passed.
Worker tests use local PostgreSQL and simulated HTTP. They cover owner-only
notification queues, replay, rollback on a lost lease, deletion and source
revocation during a fetch, retry scheduling, polling and the single-poll CLI.

### 3D verification

All 182 backend tests passed, including checks for competing workers and
stale observations. Ruff lint, formatting and Alembic checks passed.

With no dashboard or API running in the test, a worker subprocess detected
a local HTML change. It exited after flushing the result and before commit.
PostgreSQL rolled back the writes. After the test expired the lease, a new
worker recovered the match. The paused subscriber received its match only
after resume. A further unchanged poll produced no duplicate events or
outbox entries.

## Stage 4 — Notifications

- [x] **4A** Build a local Mailpit test sender and notification templates.
- [x] **4B** Add verified Telegram linking and optional SMTP.
- [x] **4C** Deliver queued messages with retries, preferences and deduplication.

### 4A verification

All 189 backend tests passed, including seven notification tests.
Ruff lint, formatting and Alembic checks passed.

Sent the demo's “Results declared” event to the loopback Mailpit service.
Matched its message ID in the inbox and checked the recipient, source link,
before and after evidence, Unicode text and UTC timestamps in both MIME
parts. No external email was sent and the outbox was left untouched.

### 4B verification

Applied migration `0004` locally. All 196 backend tests passed.
Ruff lint, formatting and Alembic checks passed.

Exercised the channel API against PostgreSQL with simulated Telegram
and SMTP transports. Tests cover private chats, account isolation, token
replacement, expiry, replay, unlinking, TLS failures and missing settings.
No live bot or external SMTP credentials were configured.

### 4C verification

The 13 delivery and channel tests and 128 offline tests passed. The
opt-in Mailpit test verified a synthetic inbox by code and checked both
versions of a queued alert. Provider failures and retries were simulated.
The remaining 61 backend tests passed, bringing the total to 202 tests
across the separate runs. Alembic reported no schema drift.

## Stage 5 — Dashboard

- [x] **5A** Registration, login and responsive dashboard.
- [x] **5B** Create watches and preview rules.
- [x] **5C** Watch details, history, scheduling and controls.
- [x] **5D** Settings, notification linking and error handling.

### 5A verification

Chrome tests at 1440 and 390 pixels covered sign-in, registration, filtering,
search, expired sessions and sign-out. A separate real API test used an
isolated PostgreSQL schema and Vite to verify the HttpOnly cookie,
session restoration, sign-out and subsequent sign-in.

### 5B verification

Six Chrome tests passed, covering desktop and mobile layouts, rule changes,
minimum intervals, empty catalogues and an ambiguous save response.
The live browser test verified that preview left the watch list empty,
confirmation created one watch and one pending job, and the saved watch
survived reload and a new session. The test used an isolated source and
database schema. Frontend lint and production build passed.

### 5C verification

Watch API tests check ownership, separate subscriber histories, retries
and scheduling. Desktop and mobile browser tests cover event paging,
historical evidence, unavailable sources and deletion confirmation.
The real API test paused and resumed a watch, then edited and deleted
a second watch without removing the first watch or its shared job.

### 5D verification

All 12 desktop and mobile browser tests, 21 focused backend tests and
both live dashboard tests passed. A temporary user verified email through
the dashboard, created a watch and received an alert in local Mailpit
with Telegram disabled. The browser also exercised pause, resume, editing
and deletion. Telegram linking used simulated responses. No external
provider credentials were used. Frontend lint, build and Ruff passed.

## Stage 6 — Exam, admission and government notice monitoring

- [x] **6A** Review candidate sources and record access policies.
- [x] **6B** Add supported adapters and distinguish announcements from speculation.
- [x] **6C** Add exam, year, session and admission filters.
- [x] **6D** Verify historical fixtures, layout changes and unrelated notices.

### 6A verification

The [notice registry](../backend/app/notice_registry.py) records seven exact
URLs, including the four original candidates. All seven remain disabled.
CBSE and NTA notice boards need polling and reuse review. The CBSE results
and www NTA hosts could not be verified. JEE Main and JoSAA have explicit
link and reproduction conditions. The PIB press release feed redirected
even when the www destination was tested directly.

Registry tests check that importing twice preserves operator changes,
creates no jobs and keeps candidates out of the public catalogue.

### 6B verification

Synthetic CBSE and NTA boards exercise initial baselines, changed and new
links, expected dates, speculation, duplicate checks and failed parsing.
The worker and API restrict the declaration rule to the two configured
notice boards. The browser test uses a simulated catalogue. No live
integrations were enabled.

### 6C verification

Both notice rules accept optional exam or programme, year and session
filters. Tests cover admission openings, missing and conflicting details,
publication dates, Class X and XII, numbered sessions and stored rule
edits. Desktop and mobile tests preview and save filtered admissions
watches on a simulated board. The live catalogue remains unchanged.

### 6D verification and Stage 6 completion

Replayed [historical CBSE and NTA headlines](../backend/tests/fixtures/notice_sources.md)
in simulated layouts. Tests cover alternate containers, ambiguous links,
unrelated announcements, session and academic year mismatches, and duplicate
checks. In isolated PostgreSQL the simulated worker queued one email for
the Class XII release and none for the expected date or Class X watch.
No external message was sent. Live boards remain disabled pending permission
and verification against actual page layouts.

## Stage 7 — MVP release and deployment

- [x] **7A** Run integration and security checks and measure resource usage.
- [x] **7B** Prepare production Compose, HTTPS, backups and recovery.
- [x] **7C** Evaluate hosting eligibility, quotas, uptime and billing safeguards.
- [x] **7D** Deploy to an approved independent host or demonstrate locally.
- [x] **7E** Run a 24-hour monitoring test and document limitations.

### 7A verification

The [local release checks](RELEASE_CHECKS.md) cover the backend, dashboard,
Mailpit, failure recovery and a simulated shared poll for 25 watches.
Live browser tests now use temporary ports alongside the development app.

### 7B verification

The [production rehearsal](PRODUCTION.md) validated HTTPS through Caddy,
cookie and origin checks, migrations, backups, restoration of a linked
watch and refusal to overwrite an existing database. The installation
used a separate loopback stack with external delivery disabled.

### 7C verification

The [hosting review](HOSTING.md) compares the local demo, an existing
independent machine and four cloud options against the ₹0 budget.
OCI A1 is a conditional trial candidate. Account acceptance, regional
capacity and uninterrupted uptime remain unverified. No provider
account was created and no paid resources were enabled.

### 7D verification and 7E complete

[Production](https://internet-watchdog.vercel.app/) serves the dashboard
and FastAPI from Vercel. Supabase runs PostgreSQL and checks for due
work every 20 seconds. Production alerting uses the account inbox. Mailpit
verified the separate email flow locally. The release includes public
page monitoring, shopping, comparison history and price watches.

On 27 December the [first production run](RELEASE_CHECKS.md#production-monitoring-run)
failed the 17-minute limit despite 184 successful readings and the expected
alert counts. The restart finished at 09:10 UTC with 184 successful readings.
Health passed. The homepage exceeded the limit by 22.461 milliseconds and
recorded zero of one expected alert. Its keyword was present at baseline.

On 28 December the scheduler moved to 20-second dispatch. The worker can
continue to another host after a deferral. The [controlled release
probe](../deploy/vercel/README.md#test-a-real-keyword-transition) exercises
one keyword appearance and subsequent deduplication without editing the homepage.

On 29 December 2026, both [production monitors](RELEASE_CHECKS.md#production-monitoring-run)
passed on `c63953d`. All 192 readings succeeded. The longest gap was
15 minutes 24.455 seconds. The controlled change generated one in-app alert
and the unchanged page generated none. Production SMTP remains unverified.

### In-app release · 29 December 2026

Read status now syncs across devices. The inbox can show unread alerts
only. The dashboard refreshes scheduled counts while visible and retains
the last readings if an update fails. Email recovery reports its availability
before collecting an address. The release uses in-app notifications only.
See the [release record](RELEASE_CHECKS.md) for verification and limitations.
