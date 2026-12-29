# Release checks

## In-app release · 29 December 2026

The release uses the dashboard inbox. Production email delivery, email
password recovery and Telegram are disabled. Migration 0009 adds a nullable
read timestamp and an index for account inbox queries. Existing alerts stay
intact. A browser with local read markers syncs them when it loads those alerts.

| Verification | Result |
|---|---|
| API and worker suite including the live INR search | 277 passed |
| Real local browser sessions, Mailpit delivery and isolated restore | 4 passed |
| Desktop and mobile browser suite including live image search | 41 passed |
| Ruff, ESLint, production build and local migration comparison | Passed |
| Hosted verification | Public bundle, readiness, authentication, account isolation, inbox read endpoint and sign-out passed. A Galaxy S25 256 GB search returned seven priced offers and one unpriced link across three checked sources. The temporary account was removed. |

The 24-hour report below covers the earlier worker release. The inbox
changes did not modify scheduling. The restore drill used synthetic data.
Live retailer coverage varies by product and time.

## Public monitoring and shopping release

26 December 2026. The release covers public pages, shopping, the signed-in
inbox and local email verification. Production SMTP and Telegram are disabled.

| Check | Result |
|---|---|
| API and workers | 271 passed including the live INR store check and Mailpit delivery |
| Desktop and mobile UI | 35 passed including the public Commons image query |
| Browser with a real local API | 2 passed, including registration, verification, matching, inbox, Mailpit, account restore and monitor controls |
| PostgreSQL restoration | 1 passed using two disposable local Compose databases |
| Shared-source load | 2 passed with 25 watches, one fetch, 25 events and 25 queued messages |
| Static analysis and schema | Ruff, ESLint, production build and Alembic comparison passed |
| Production smoke | Homepage and readiness returned 200. Unauthenticated alerts returned 401 and unauthorized polling returned 403. A disposable account registered, logged in, retrieved an empty inbox, searched INR offers and logged out. The account was removed. |
| Production mobile browser | Chrome at 390 pixels registered a disposable account, opened the inbox, checked disabled delivery settings, restored the session on reload and signed out. The account was removed. |

The live public-only shopping query returned three priced offers and four
links without a verified price. Site access and prices vary between requests.
The shared-source fixture took 1.178 seconds wall time and 0.594 seconds
CPU on one run. A second run measured 0.31 MiB of peak traced allocations.
This is a simulated local workload. It does not measure cloud capacity.

### Recovery and shopping follow-up, 26 December

The local Chrome and Mailpit flow verified a channel, delivered an alert,
requested a password reset, received a change notice and reopened the
existing monitor with the replacement password. API tests covered unknown
accounts, cooldown, invalid and expired codes, reuse, session revocation
and unconfigured mail. External SMTP delivery is still unverified.

The backend suite passed 273 tests with one optional retailer check skipped.
The separate live retailer run passed together with the updated authentication
suite. All 39 browser checks passed including the public image query.
Extension checks use simulated store markup and a real browser comparison
form. They do not establish live availability at every store.

### Production monitoring run

**26 December incident**. A Git deployment at 08:12 UTC served 404s from
the production alias. Cron continued to run, but the worker could not receive
its requests. After rollback the health monitor recorded a reading at
08:24:02 UTC and the homepage at 08:25:00 UTC. The respective gaps of
26m 03s and 24m exceed the 17-minute gate. Preserve the full scheduled report
and require a fresh uninterrupted run before signing off reliability.

**Original run failed on 27 December at 07:44 UTC.** Both monitors exceeded
the maximum interval. All recorded requests succeeded, but the readings
cannot establish availability during the missed checks.

| Monitor | Span | Readings | Errors | Longest gap | Alerts |
|---|---|---:|---:|---|---:|
| Homepage | 24h 24m | 92 | 0 | 23m 59.973s | 1 |
| Health | 24h 26m 02s | 92 | 0 | 26m 02.573s | 0 |

The original watches and cleanup job were gone. Only the two restart
accounts remained among the test accounts. The normal scheduler was active.

**Restart on 40079d7 failed on 27 December at 09:10 UTC.**

| Monitor | Span | Readings | Errors | Longest gap | Alerts (actual / expected) | Result |
|---|---|---:|---:|---|---|---|
| Homepage | 24h 16m 02s | 92 | 0 | 17m 00.022461s | 0 / 1 | Failed |
| Health | 24h 14m 02s | 92 | 0 | 16m 02.522906s | 0 / 0 | Passed |

The homepage exceeded the strict limit by 22.461 milliseconds. “Alerts inbox”
was present at baseline. The rule requires a transition from absent to present,
so zero alerts do not establish a delivery failure. Repeat with a controlled
keyword change and check scheduling delays against the same limit.
Both temporary accounts and the finish job were gone at 09:16 UTC.
The normal watchdog-poll job remained enabled.

**Phase 7E passed on c63953d at 12:16 UTC on 29 December 2026.**

| Monitor | Span | Readings | Errors | Longest gap | Alerts (actual / expected) | Result |
|---|---|---:|---:|---|---|---|
| dec28-transition | 24h 17m 58.731s | 96 | 0 | 15m 22.257s | 1 / 1 | Passed |
| dec28-unchanged | 24h 17m 56.391s | 96 | 0 | 15m 24.455s | 0 / 0 | Passed |

The changing page started pending and produced exactly one event after
publication. The health control stayed quiet. Both test accounts and the
finish job were removed. The scheduler remained active every 20 seconds.
This run covered two controlled URLs and in-app alerts. It did not verify
external email delivery, third-party retailer access or sustained high load.

```sql
select * from watchdog_release.soak_results order by probe;
select jobname, active from cron.job
where jobname in ('watchdog-poll', 'watchdog-finish-dec26', 'watchdog-finish-40079d7', 'watchdog-finish-dec28');
```

Both rows must pass. Each must span 24 hours or more with no failed
readings, no gaps over 17 minutes and the expected number of matches.
The temporary job should remove itself and the normal scheduler should
remain active. Evaluate each pair of results independently.

### Reproduce the additional release checks

Run from the repository root with the local database and Mailpit running.
The restore drill uses the Compose database service and requires permission
to create temporary databases. It dumps a synthetic watch, restores the
archive into a second database, checks the schema revision and linked
watch, then drops both test databases. It never copies production data.
The two network flags enable public retailer and Wikimedia requests.

```powershell
Push-Location backend
try {
    $env:TEST_INR_STORES = "1"
    .\.venv\Scripts\python.exe -m pytest -q tests tests/mailpit_delivery.py
    .\.venv\Scripts\python.exe -m pytest -q tests/restore_drill.py tests/dashboard_live.py
} finally {
    Remove-Item Env:TEST_INR_STORES -ErrorAction SilentlyContinue
    Pop-Location
}
npm.cmd --prefix frontend run build
$env:TEST_COMMONS = "1"
try { npm.cmd --prefix frontend run test:ui } finally { Remove-Item Env:TEST_COMMONS }
```

## Stage 7A — Local release checks

Run on 18 December 2026 on Windows with Python 3.12.13, Node 24.16.0,
Chrome, PostgreSQL 17 and local Mailpit. The development dashboard and
worker stayed running. Tests used disposable database schemas, simulated
publisher responses and local email capture.

## Results

| Check | Passed | Coverage |
|---|---:|---|
| Backend | 250 | API, parsing, worker recovery, persistence, delivery and security regressions |
| Live integrations | 3 | Browser sessions, email verification, queued match and Mailpit delivery |
| Playwright | 17 | Desktop and phone layouts with simulated API responses |
| Standalone proxy smoke test | 1 | App shell, API metadata and database readiness |
| Worker profile | 2 | Separate timing and allocation runs |

Ruff, ESLint, the TypeScript production build and Alembic schema comparison
passed. Security regression cases include CSRF headers, session and watch
ownership, invalid registration input, channel verification, private DNS
answers, redirects and response limits. These checks cover the tested local
configuration. Production TLS, host configuration and independent security
review remain outside this run.

## Local measurements

| Component | Memory | CPU |
|---|---:|---:|
| API | 87.5 MiB | 0.00% |
| Worker | 94.5 MiB | 0.16% |
| Vite development server | 85.9 MiB | 0.00% |
| PostgreSQL | 64.87 MiB | 0.14% |
| Mailpit | 20.73 MiB | 0.00% |

The first three rows use Windows process working sets and CPU time divided
by 9.5 seconds of idle wall time, expressed as a percentage of one core.
The last two use a single Docker stats sample. These exclude browser, VM
and launcher overhead. Python gzip at level 6 compressed the built JavaScript
bundle to 81,090 bytes.

After one warmup, 50 sequential localhost readiness requests through Vite
using one HTTPX client returned the expected ready response. Median latency
was 16.0 ms, the 95th percentile was 35.7 ms and the maximum was 37.6 ms.

With 25 users watching one simulated page, a single poll took **1.140 s**
of wall time and 0.641 s of Python process CPU. One fetch produced one new
observation, 25 distinct watch events and 25 pending emails. A separate run
peaked at 0.30 MiB of traced Python allocations during the poll. This excludes
existing process memory, native allocations, database memory, fixture setup,
real publisher latency and delivery. These are single-run observations.
Capacity and uptime remain unverified.

## Repeat locally

Install the locked dependencies, apply migrations and start the local API
as described in the [README](../README.md). Run the following in PowerShell
from the repository root with Chrome installed. The UI suite uses port 4173.

```powershell
docker compose up -d --wait db mailpit
backend\.venv\Scripts\ruff.exe check backend
backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini check
backend\.venv\Scripts\python.exe -m pytest backend -q --durations=5
backend\.venv\Scripts\python.exe -m pytest backend/tests/dashboard_live.py backend/tests/mailpit_delivery.py -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run test:ui
backend\.venv\Scripts\python.exe -m pytest backend/tests/resource_profile.py -q -s
docker stats --no-stream internet-watchdog-db-1 internet-watchdog-mailpit-1
```

The live browser tests pass the isolated API port directly to the test
proxy. Launch them through pytest so their registration requests stay
within the temporary database schema. Mailpit retains local test messages.
