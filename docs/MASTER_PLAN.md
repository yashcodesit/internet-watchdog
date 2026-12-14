# Internet Watchdog --- Master Project Blueprint v2

> Tell us what you're waiting for. Close the application. We'll keep watching supported sources.

**Status:** Planning \| **Budget target:** ₹0 for development and initial experiments \| **Approach:** Build, test and finish one stage at a time.

## 1. Problem statement

People repeatedly check websites for results, admissions, internships, discounts, notices and research papers. Information is scattered, updates are unpredictable, and missing an update can mean missing an opportunity. Existing tools often solve only one of these problems.

## 2. Proposed solution

Internet Watchdog is a web application that accepts a user's instruction, finds supported sources, checks them periodically and sends an alert when the requested condition is met. Think of it as a personal assistant that checks noticeboards for you. The user's device does not need to remain on if the monitoring backend is running on an independent server.

Examples: - Notify me when CBSE Class 12 results for 2027 are officially declared. - Notify me when JEE Main Session 1 results are published. - Notify me when this exact laptop costs less than ₹50,000 on any supported store. - Notify me when any company in my list opens a software internship. - Notify me when a new paper about multi-agent systems appears. - Notify me when a government notice changes or admissions open. - Later: notify me when my MUJ SLCM attendance falls below 75%.

## 3. Product boundaries

We monitor selected, permitted sources, not the entire internet. Alerts are periodic rather than guaranteed instantaneous. We never bypass CAPTCHA, access restrictions, paywalls or website security policies. A public URL does not automatically imply permission to automate access. Prefer official APIs, RSS feeds and authorized data feeds. Unsupported sources must be clearly labelled. No purchases, applications or account changes are performed automatically.

### MVP (Stages 1--7)

A working web app with accounts, public URL monitoring, keyword/text/price conditions on supported sources, scheduled background checks, email or Telegram alerts, history, pause/resume/delete, and a small public exam/notice source catalogue. Structured forms come before AI. A single supported source per watch is sufficient initially.

### Expanded product (Stages 8--12)

Multi-source internship and price monitoring, research feeds, natural language, source discovery, authorized account integrations and optional authenticated browsers. MUJ and other short-lived sessions are explicitly deferred.

## 4. Free-first technology stack

  -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  Layer                   Selected technology                                                       Why / cost caveat
  ----------------------- ------------------------------------------------------------------------- ---------------------------------------------------------------------------------------------------------
  Language                Python 3.12, TypeScript                                                   Free, widely supported

  Frontend                React + Vite + Tailwind CSS                                               Free libraries; simple dashboard

  Backend                 FastAPI + Pydantic                                                        Validates requests and exposes APIs

  Database                PostgreSQL                                                                Free open-source database; Docker locally

  ORM/migrations          SQLAlchemy + Alembic                                                      Database access and versioned schema

  HTTP fetching           HTTPX                                                                     Async requests, timeouts

  HTML parsing            Beautiful Soup + lxml                                                     Extract relevant text and fields

  Feed parsing            feedparser                                                                RSS/Atom feeds

  Scheduling              PostgreSQL due-job table + dedicated Python worker                        Avoid Redis/Celery initially; durable jobs

  Dynamic pages           Playwright + Chromium (later)                                             Free software, potentially expensive compute

  Authentication          Argon2 password hashing + opaque server-side sessions                     No paid auth provider required

  Notifications           Telegram Bot API; SMTP or local Mailpit                                   Telegram generally free for normal bot use; SMTP subject to provider quotas; Mailpit only tests locally

  AI (later)              Ollama + suitable locally runnable model; rule-based fallback             No paid LLM API required; hardware and model licence constraints

  Semantic matching       sentence-transformers (optional)                                          Local embeddings; no paid vector API

  Testing                 pytest, Vitest, Playwright tests                                          Free

  Tooling                 Git, GitHub, VS Code, Ruff, ESLint                                        Free tooling / account limits apply

  Packaging               Docker Engine + Compose                                                   Free open-source runtime; Docker Desktop licensing differs

  CI                      GitHub Actions                                                            Free allowances depend on repository/account

  Hosting                 Local Docker first; optional free-tier VM or existing always-on machine   No guaranteed free 24/7 cloud capacity
  -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

Avoid adding Kubernetes, Redis, Celery, paid search APIs, paid LLMs or a vector database until measured needs justify them. PostgreSQL can support both application data and initial job scheduling. Consider pgvector only if semantic search becomes necessary.

## 5. What does "free" actually mean?

All core software can be developed without purchasing licences or API credits. Local testing needs an existing computer, internet and electricity. A free hosting plan may sleep, suspend workers, limit storage, require a payment card or change its terms. A sleeping server cannot reliably monitor continuously. Free static frontend hosting does not run background Python workers.

Deployment options: - Local Docker: ₹0 incremental software cost; monitoring stops when the computer is off. - Existing always-on PC/server: independent of the user's browser, but electricity and connectivity still matter. - Free-tier cloud VM, e.g. Oracle Cloud Always Free if eligible and available: potentially suitable for a small worker and database; capacity, reclamation, quotas and terms must be checked at deployment. - Optional static frontend hosting such as GitHub Pages or Cloudflare Pages: backend still needs a separate running host; configure HTTPS and authentication correctly.

Do not enable billable resources or enter payment details without the owner's approval. No hosting provider has been selected or verified for current availability. If no free always-on host is available, release a local demo rather than claiming reliable 24/7 service. Production at scale may require funding.

## 6. Architecture in simple terms

``` text
User → React dashboard → FastAPI → PostgreSQL (watches and jobs)
                                      ↓
                              Background worker
                                      ↓
                       API / RSS / HTML source adapters
                                      ↓
                        Normalize → Evaluate → Verify
                                      ↓
                          Event + notification outbox
                                      ↓
                            Telegram / Email sender
```

The frontend is the control panel. The database remembers instructions. The worker is the assistant that actually checks websites. The condition evaluator decides whether an update matters. The notification sender delivers the message. Closing the dashboard has no effect on an independently running worker.

## 7. How a watch works

1.  User enters a URL or chooses a supported source and condition.
2.  Backend validates the URL, permissions, condition and available interval.
3.  User previews the rule and confirms it.
4.  Worker performs an initial check and saves a baseline. For threshold conditions, show whether the condition is already met and optionally alert immediately; for change/new-item conditions, do not alert on historical content by default.
5.  Scheduler selects due jobs from PostgreSQL. Worker fetches only permitted data.
6.  Adapter converts raw data into structured facts (title, price, date, link, availability, etc.).
7.  Evaluator compares facts with the condition and previous state.
8.  A verified match creates an event and notification record in a single database transaction.
9.  Notification sender delivers an alert with source link, evidence and observation time.
10. Dashboard shows last successful check, next check, status and history.

A fetch error, blocked request or missing field is not evidence that a product disappeared or a result was declared. Record the error and retain the last successful state.

## 8. Monitoring strategies and real examples

  -------------------------------------------------------------------------------------------------------------------------------------------
  Type                     Sources                                                   Matching rule
  ------------------------ --------------------------------------------------------- --------------------------------------------------------
  Public notice            Official HTML/RSS/API                                     Relevant text or document changes

  Exam results             Official CBSE/NTA/JEE sources                             Confirm exam, year, session and actual declaration

  Price/stock              Permitted retailer APIs, feeds or pages                   Exact product variant, in stock, price below threshold

  Internship discovery     Public ATS job feeds and permitted company career pages   New role matches keywords, location and eligibility

  Research                 arXiv, Crossref, OpenAlex or other supported APIs         New matching paper, publication date and identifier

  Private portal (later)   Approved API/OAuth or permitted browser session           User-specific attendance, marks or notices
  -------------------------------------------------------------------------------------------------------------------------------------------

### Results and admissions

Start with a curated registry of official sources, e.g. https://www.cbse.gov.in/, https://results.cbse.nic.in/, https://www.nta.ac.in/, https://jeemain.nta.nic.in/. These are candidate sources, not verified integrations. Distinguish expected dates, announcements of future dates and actual result publication. Require official evidence before sending a declaration alert. No roll number is needed for public announcements. Individual marks are out of MVP scope.

### Laptop prices across platforms

User specifies model, CPU/GPU, RAM, storage, condition, currency and target price. A watch links to multiple verified listings. Normalize prices and stock, distinguish exchange/bank discounts from unconditional prices, and never substitute a different variant. Example: ₹49,999 on a supported store triggers a strict below-₹50,000 rule; ₹50,000 does not. Candidate retailers such as Amazon, Flipkart and Croma require access and licence checks; do not promise coverage before approval. Start with a fixture/demo adapter if no permitted live retailer is available.

### Internships from a company list

User selects companies or enters supported career URLs, role keywords, remote/location, graduation year and optional stipend. Prefer public job board APIs such as supported Greenhouse/Lever boards where permitted. Normalize job ID, company, role, location, application URL and posted date. Unknown stipend or eligibility must be labelled unknown, not invented; strict filters exclude unknown values unless user opts in. Deduplicate by stable source ID and canonical URL, with conservative cross-source matching. New listing and reopened listing policies are explicit.

### Research papers

Use public scholarly APIs/feeds with their rate limits. Track DOI or arXiv identifier and publication date. Start with keyword matching, then optional local semantic similarity. Distinguish preprints from peer-reviewed publications and revisions from new papers.

## 9. Database design

  -----------------------------------------------------------------------------------------------------------
  Table                               Key fields / purpose
  ----------------------------------- -----------------------------------------------------------------------
  users                               id, email, password_hash, created_at

  sessions                            hashed session token, user_id, expires_at

  sources                             id, canonical_url, adapter, access_policy, minimum_interval, enabled

  watches                             id, user_id, type, condition_json, interval, status, alert_policy

  watch_sources                       watch_id, source_id, mapping/configuration

  jobs                                source_id, next_run_at, lease_until, attempts, status

  observations                        source_id, fetched_at, normalized_data, content_hash, status

  watch_state                         watch_id, source_id, last_match, baseline, last_processed_observation

  events                              watch_id, source_id, evidence, dedupe_key, created_at

  notification_channels               user_id, channel_type, verified destination, enabled

  notification_outbox                 event_id, channel_id, attempts, next_attempt_at, status

  connections (later)                 user_id, provider, encrypted secret reference, expiry, status
  -----------------------------------------------------------------------------------------------------------

Use UUIDs, UTC timestamps, foreign keys, unique deduplication keys and indexes on due jobs and user IDs. Keep private source keys scoped to the user/connection. Never share private observations across accounts. Limit raw snapshot retention (proposed 30 days), retain useful event history, and implement deletion/backup policies.

## 10. API contract (initial)

  ------------------------------------------------------------------------------------------------------------------
  Method                  Route                                       Purpose
  ----------------------- ------------------------------------------- ----------------------------------------------
  POST                    /auth/register, /auth/login, /auth/logout   Account/session management

  GET                     /auth/me                                    Current user

  GET                     /sources                                    Supported source catalogue

  POST                    /watches/preview                            Validate rule and source; no watch activated

  POST                    /watches                                    Create watch

  GET                     /watches, /watches/{id}                     List/detail for owner

  PATCH                   /watches/{id}                               Edit/pause/resume

  DELETE                  /watches/{id}                               Delete watch

  POST                    /watches/{id}/check                         Request rate-limited check

  GET                     /watches/{id}/events                        History

  POST                    /channels                                   Configure and verify notification channel

  GET                     /health/live, /health/ready                 Process and dependency health
  ------------------------------------------------------------------------------------------------------------------

All user routes enforce ownership. Preview and check-now use the same network safety rules as scheduled checks. Return useful validation errors without exposing secrets.

## 11. Background processing and reliability

A dedicated worker polls for due jobs, claims them transactionally using PostgreSQL row locks (e.g. FOR UPDATE SKIP LOCKED), and records a time-limited lease. Release the transaction before network I/O. Recover expired leases after crashes. Use bounded concurrency, per-domain rate limits, timeouts, conditional HTTP requests when supported, exponential backoff with jitter and Retry-After handling. Stop on persistent access denial. Schedule the next check durably. Use idempotent observation/event processing and a transactional outbox; external notification delivery is at-least-once, not guaranteed exactly once.

Suggested starting intervals, subject to source policy: notices 1--3 hours; exam results 15--60 minutes during relevant windows; prices 1--3 hours; internships 3--6 hours; research 6--12 hours. User preferences cannot override source limits.

Shared monitoring: 10,000 students watching the same public result should reuse one source check per permitted interval, not 10,000 checks. Evaluate each subscription against the shared observation. Private and personalized data cannot be shared. A source with no active subscribers can be unscheduled.

Statuses: active, checking, matched, paused, degraded, unsupported, login_required (later). Show last successful check separately from last attempted check. Display stale data warnings.

## 12. Security and responsible access

-   Validate HTTPS URLs; prevent SSRF by blocking private, loopback, link-local and cloud metadata addresses, including IPv6 and redirects; resolve/check addresses at connection time and use restricted network egress. Apply response size and timeout limits. Test DNS rebinding and redirect cases.
-   Start with an allowlist of reviewed sources. Record terms, API limits and robots guidance; robots.txt alone is not permission.
-   Use Argon2id password hashing, secure HttpOnly SameSite cookies, CSRF protection, HTTPS, login throttling and strict user ownership checks.
-   Escape fetched content in the UI; treat all website text as untrusted, including AI prompt injection attempts. AI cannot execute arbitrary commands or authorize new sources.
-   Keep secrets out of Git, logs and client code. Use environment secrets or encrypted storage with a separately protected key.
-   Collect minimal personal data, allow deletion and channel disconnection, and redact logs. No third-party passwords in MVP.
-   Never silently claim success on failed checks. Provide source evidence, timestamp and a way to report incorrect alerts.

## 13. Repository structure

``` text
internet-watchdog/
  README.md
  docs/                 # architecture, decisions, stage checklists
  backend/
    app/
      api/              # routes and auth
      models/           # database tables
      schemas/          # validated inputs
      adapters/         # HTML, RSS, API, domain-specific readers
      evaluator/        # conditions and matching
      worker/           # durable scheduling and fetching
      notifications/    # outbox and senders
      security/         # URL and access safeguards
      config.py
      main.py
    migrations/
    tests/fixtures/     # fake pages and API responses
    pyproject.toml
  frontend/
    src/
      pages/
      components/
      api/
    package.json
  infra/
  compose.yaml
  .env.example
  .gitignore
  .github/workflows/
```

## 14. Stage-by-stage implementation plan

Each stage has small parts and a completion gate. Do not start the next stage until its predecessor passes the gate. All stages are currently pending. Estimates are deliberately omitted until developer availability and source access are known.

### Stage 0 --- Foundation and local setup

-   [ ] 0A: Create Git repository, README, architecture decision log and stage tracker.
-   [ ] 0B: Install Python, Node LTS, Git and Docker/Compose; record tested versions.
-   [ ] 0C: Scaffold FastAPI, React/Vite and PostgreSQL; add .env.example and ignore secrets.
-   [ ] 0D: Add health endpoints, basic lint/test scripts and CI. **Gate:** Fresh clone starts locally using documented commands; frontend reaches backend; database connection and smoke tests pass.

### Stage 1 --- Core monitoring engine (no UI or AI needed)

-   [ ] 1A: Define adapter interface and normalized observation schema.
-   [ ] 1B: Build safe HTTP fetcher with URL allowlist, SSRF checks, limits and errors.
-   [ ] 1C: Implement HTML text extraction and RSS reader using fixtures.
-   [ ] 1D: Implement keyword appears, text changed, numeric threshold and stock conditions.
-   [ ] 1E: Add baseline comparison, evidence and duplicate suppression tests. **Gate:** CLI/demo reads controlled fixture pages and detects changes correctly; unchanged pages and failed fetches never create false alerts. Test one reviewed live public source if available.

### Stage 2 --- Persistence and watch API

-   [ ] 2A: Create SQLAlchemy models and Alembic migrations.
-   [ ] 2B: Implement registration, login, logout and owner checks.
-   [ ] 2C: Implement watch CRUD, preview and source catalogue.
-   [ ] 2D: Persist observations, watch state and events. **Gate:** Watches survive restart; one user cannot access another user's watches; invalid conditions rejected.

### Stage 3 --- Always-running background worker

-   [ ] 3A: Add due-job scheduling, leases and crash recovery.
-   [ ] 3B: Add source sharing, domain throttling and retries.
-   [ ] 3C: Connect worker to evaluator and transactional event/outbox creation.
-   [ ] 3D: Test pause/resume, stale data and duplicate jobs. **Gate:** Close the dashboard and change a fixture; worker detects it without user interaction. Restart worker mid-job and verify recovery without duplicate events.

### Stage 4 --- Notifications

-   [ ] 4A: Implement local Mailpit/test sender and notification templates.
-   [ ] 4B: Add Telegram bot connection using verified user-specific linking; optional SMTP.
-   [ ] 4C: Add outbox delivery, retries, channel preferences and dedupe. **Gate:** A real test notification reaches a verified destination with source, evidence and time; simulated failure is retried. No cross-user delivery.

### Stage 5 --- Dashboard

-   [ ] 5A: Build registration/login and responsive dashboard.
-   [ ] 5B: Build create-watch form and rule preview.
-   [ ] 5C: Add watch detail, event history, status, last/next check and controls.
-   [ ] 5D: Add settings, notification linking and helpful errors. **Gate:** A new user can create, receive, pause, resume and delete a watch without using the terminal.

### Stage 6 --- Exam, admission and government notice monitoring

-   [ ] 6A: Review official candidate sources and create source registry with access policies.
-   [ ] 6B: Implement adapters for a small supported set; distinguish announcement from speculation.
-   [ ] 6C: Add exam/year/session and admission filters.
-   [ ] 6D: Test historical fixtures, changed page layouts and unrelated notices. **Gate:** Simulated official result release triggers correct alerts; expected-date notices do not. Publish only verified supported sources.

### Stage 7 --- MVP release and deployment

-   [ ] 7A: Run full integration/security tests and measure resource usage.
-   [ ] 7B: Create production Compose config, HTTPS, backups and recovery guide.
-   [ ] 7C: Evaluate free hosting eligibility, quotas, uptime and billing safeguards.
-   [ ] 7D: Deploy to an approved independent host if available; otherwise local demo.
-   [ ] 7E: Run a 24-hour monitoring soak test and document limitations. **Gate:** End-to-end watch works on chosen deployment; backups restore; device-off claim only made after independent-host test. MVP complete.

### Stage 8 --- Multi-source internships

-   [ ] 8A: Add company list and watch-to-many-sources support.
-   [ ] 8B: Implement permitted public ATS adapters and normalized job schema.
-   [ ] 8C: Add filters, dedupe and optional daily digest. **Gate:** New matching internship across two supported sources triggers one appropriate alert; unknown eligibility handled explicitly.

### Stage 9 --- Multi-platform price and stock tracking

-   [ ] 9A: Define product identity and variant matching schema.
-   [ ] 9B: Verify retailer access; implement authorized adapters or clearly labelled demo fixtures.
-   [ ] 9C: Add price history, stock and discount distinctions. **Gate:** Correct variant below threshold alerts; wrong variant, conditional discount and unavailable listing do not. Live coverage depends on access approval.

### Stage 10 --- Research monitoring

-   [ ] 10A: Implement permitted scholarly API/feed adapters.
-   [ ] 10B: Add topic/date filters and DOI/arXiv dedupe.
-   [ ] 10C: Optional local embeddings with relevance threshold and test dataset. **Gate:** New matching paper alerts once; old papers and revisions follow configured policy.

### Stage 11 --- Natural language and source discovery

-   [ ] 11A: Define structured watch JSON and deterministic rule parser.
-   [ ] 11B: Add optional Ollama model with schema validation; benchmark local hardware.
-   [ ] 11C: Build curated source discovery and ask clarifying questions for missing fields.
-   [ ] 11D: Show interpreted rule and require user confirmation before activation.
-   [ ] 11E: Optional permitted search integration if a suitable free quota exists. **Gate:** Natural-language examples become correct validated watches; unsupported or ambiguous requests never silently activate. AI is not required for scheduled checks.

### Stage 12 --- Authenticated monitoring (deferred)

-   [ ] 12A: Review provider permissions and privacy/security requirements.
-   [ ] 12B: Implement OAuth Authorization Code + PKCE for one supported API, minimal scopes and approved token renewal.
-   [ ] 12C: Build connection manager, encrypted token storage, revocation and login-required status.
-   [ ] 12D: Investigate MUJ SLCM (https://mujslcm.jaipur.manipal.edu/) with university approval: idle/absolute timeout, supported API, session restoration and restrictions.
-   [ ] 12E: Only if permitted, prototype isolated Playwright sessions and interactive reconnection. Never bypass session expiry, CAPTCHA or OTP. No password vault by default.
-   [ ] 12F: Consider browser extension or email-based monitoring as fallback; extension stops when device/browser is unavailable. **Gate:** Approved private integration works with isolated accounts and safe expiry handling. If MUJ cannot support unattended authorized access, mark it unsupported for 24/7 private monitoring; public watches continue unaffected.

### Stage 13 --- Scale and polish (optional)

Measure bottlenecks before introducing Redis/Celery, more workers, pgvector or paid hosting. Add web push, digests, accessibility, observability, source health dashboards and adapter maintenance. Gate: load test demonstrates target capacity within approved budget and source limits.

## 15. Test matrix

  ----------------------------------------------------------------------------------------
  Scenario                                     Expected result
  -------------------------------------------- -------------------------------------------
  Initial text baseline                        No historical change alert

  Price 50,000, target strictly below 50,000   No match

  Price 49,999, correct variant in stock       Match

  Same matching observation repeated           No repeated event

  Price rises then falls again                 New event if rearm policy enabled

  Timeout/403/429/invalid HTML                 Error/backoff; no fabricated match

  Two users watching same public source        One fetch, independent notifications

  Worker dies during processing                Lease recovery, idempotent event

  Malicious URL/redirect                       Blocked before access

  Cross-user watch access                      Denied

  App/browser closed                           Independent worker continues

  Host stopped                                 Checks stop; recover on restart

  Private session expires (later)              Pause affected watches, request reconnect
  ----------------------------------------------------------------------------------------

## 16. How we will work together

For each part: explain the concept in plain language, identify files to create/change, implement only that part, run commands/tests, review outputs and fix errors, then commit and update the checklist. Do not mark a part complete based only on code generation. Maintain docs/decisions.md and docs/progress.md with stage, part, test results, blockers and next action. Suggested commit format: `stage-1: implement safe HTTP fetcher`.

## 17. Decisions and open questions

Chosen defaults: web-first, Python backend, React frontend, PostgreSQL durable worker, no paid AI/search dependency, public sources first, Telegram as initial real notification option, local development before deployment. These are proposed decisions, not immutable requirements.

Open: operating system and available RAM, hosting eligibility, permitted live retailer/job sources, SMTP availability, actual user volume, source check frequencies and MUJ authorization. No live integrations, pricing quotas or deployment guarantees have been verified in this planning document.

## 18. Immediate next action

Start **Stage 0, Part 0A**: initialize the repository and documentation. Then install and verify the development tools in Part 0B. Do not build AI, login-required monitoring or retailer scrapers yet. The first technical goal is a safe, deterministic monitoring engine that can prove a change happened and eventually notify a user without their dashboard being open.
