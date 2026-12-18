# Stage 7A — Local release checks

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
