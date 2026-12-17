# Architecture decisions

These initial choices come from the [v2 master plan](MASTER_PLAN.md).
They describe the intended design. See [development progress](PROGRESS.md)
for what has been built and tested.

## 001 — Start with a web dashboard and API

Adopted on 2026-12-14 for Stage 0.

Use React and Vite for the dashboard and Python with FastAPI for the API.
The dashboard manages watches and displays results. Keeping the monitoring
logic in Python lets us test it with local fixtures before building the UI.

## 002 — Run checks in a separate worker

Adopted on 2026-12-14 for Stage 0.

Store watches and scheduled jobs in PostgreSQL. A Python worker picks up
due jobs so checks can continue after the user closes the dashboard.
This keeps the initial setup to one database and requires us to handle
job claiming, retries and recovery when a worker stops mid-check.

## 003 — Start with public sources and explicit conditions

Adopted on 2026-12-14 for Stage 0.

Start with permitted public APIs, RSS feeds and HTML pages. Evaluate
conditions against normalized observations so tests can reproduce why an
alert fired. Keep authenticated monitoring and natural language input for
later stages. Core checks must work without paid AI or search services.

## 004 — Deliver notifications through Telegram first

Adopted on 2026-12-14 for Stage 0.

Record notification requests in a PostgreSQL outbox alongside the events
that triggered them. A sender can then retry delivery without checking the
source again. Telegram is the first planned channel. Email can follow once
SMTP access is available.

## 005 — Parse fetched documents independently of network access

Adopted on 2026-12-16 for Stage 1A.

Each [adapter](../backend/app/adapters/base.py) receives bytes and a source
URL. The caller supplies the source UUID and fetch time. This lets tests
replay a document offline and keeps network policy in the future fetcher.
HTTP URL validation checks syntax only. The fetcher must decide which
destinations are permitted.

An [observation](../backend/app/schemas/observation.py) contains at least
one item. Missing values stay unknown, distinct from zero and false.
The content hash covers ordered items and excludes the fetch timestamp.
Equivalent decimal prices have the same hash. Feed reordering can change
the hash, so later rules should use item identities for new-entry alerts.

Adapters raise `ParseError` for malformed documents. Empty output and
invalid facts also produce a failed check, which carries no items and
cannot serve as a new baseline. This conservative rule also treats an
empty feed as missing data until a source can reliably confirm emptiness.

## 006 — Review exact HTTPS destinations before fetching

Adopted on 2026-12-16 for Stage 1B.

The [fetcher](../backend/app/fetcher.py) takes a trusted set of canonical
URLs. It starts empty. Before adding a source, record its access terms,
rate limits, robots guidance and permitted redirect targets. Keep the
allowlist separate from user input. Paths and query strings count.

Every hop must use HTTPS on port 443. The fetcher checks all DNS answers,
rejects mixed public and restricted results and connects to the first
approved IP with the original TLS hostname and Host header. A fresh
connection per hop avoids sharing sessions across hosts. The deployment
environment still needs outbound network restrictions.

Downloads have a 15-second total deadline, 5-second operation timeouts,
at most three redirects and a 2 MiB body limit. Only a nonempty HTTP 200
response with identity encoding is accepted. Servers that insist on
compression are unsupported for now. Callers should retain the previous
observation on `FetchError`. Retry scheduling belongs to the worker.

## 007 — Parse static documents offline

Adopted on 2026-12-16 for Stage 1C.

The [HTML reader](../backend/app/adapters/html.py) expects UTF-8 and
returns one item per page. It strips scripts, styles, templates and
explicitly hidden elements before collapsing whitespace. It does not run
JavaScript or compute CSS visibility. Pages without body text produce
a failed check.

The [feed reader](../backend/app/adapters/rss.py) passes an in-memory
stream to Feedparser. It keeps RSS and Atom entries in source order.
Links are evidence only. A link found in a feed never grants permission
to fetch it. Malformed feeds fail as a whole to avoid comparing partial
results with a previous snapshot.

An item's optional `published_at` records a source timestamp with an
explicit time zone, normalized to UTC. Date-only values, update times and
fetch times do not establish a publication instant. Missing publication
timestamps are omitted from serialization to keep older hashes stable.

## 008 — Evaluate each observed item independently

Adopted on 2026-12-16 for Stage 1D.

The [evaluator](../backend/app/evaluator/matching.py) returns one outcome
per current item in source order. A failed check produces no outcomes.
The caller supplies the last successful observation. Saving state and
deciding when to emit an event are separate responsibilities.

- Numeric and stock conditions report the current state from the first
  check. Decimal comparisons require matching currency, including unitless
  values on both sides. Set `require_in_stock` to check availability on
  the same item. Unknown stock cannot satisfy that requirement.
- Keyword and text rules establish a baseline on the first check.
  Keywords use case-insensitive substring matching within the title or
  body. Text changes preserve case. Both rules normalize whitespace and
  Unicode composition. Inconsistent field availability returns unknown.
- Compare entries by external ID, falling back to link. Only single-item
  observations can be compared without either identifier. Ambiguous
  identities return unknown. A new entry in a consistently keyed feed
  can introduce a keyword. Text change requires a prior version.

## 009 — Keep the last usable observation per watch and item

Adopted on 2026-12-16 for Stage 1E.

The [monitor](../backend/app/monitor.py) processes one rule for one
watch and source. It skips checks at or before the last processed time.
Failures, ambiguous identities and unknown outcomes preserve the previous
usable facts. Feed items stay in memory when they disappear from a feed,
so seeing the same entry again does not count as a new announcement.

Price and stock matches emit on a transition from a known nonmatch.
Set `alert_initial=True` to emit on the first known matching state of
each item. Keyword appearance and text changes already describe transitions.
By default, later transitions can emit again. Set `rearm=False` to limit
each item to one event for the lifetime of this monitor.

Events contain the rule, source, observation times and before-and-after
facts. A deterministic key combines the watch, source, item identity and
UTC check time so replaying the same transition gives the same key.
State resets on restart and grows with distinct items. Durable storage
and a database uniqueness constraint belong to Stage 2.

## 010 — Manage the PostgreSQL schema with Alembic

Adopted on 2026-12-17 for Stage 2A.

The [models](../backend/app/models.py) describe the current schema.
[Revision 0001](../backend/migrations/versions/0001_initial_watchdog_schema.py)
creates 11 application tables. Alembic uses the API's database settings.
Deployments apply migrations explicitly before starting the API.

- Public sources start disabled and can share one scheduled job across
  watches. Private connections are deferred. A database URL never grants
  permission to fetch a source.
- Watch conditions use the existing JSON discriminator `kind`. The API
  must validate the complete rule and enforce the source's minimum interval.
  All interval columns use seconds. Timestamps use PostgreSQL timestamptz.
- Composite foreign keys keep state tied to the correct source and ensure
  each queued delivery uses a channel owned by the event's user. Unique
  keys prevent duplicate events and repeated queue entries for the same
  event and channel. API access checks are still required.
- Deleting a user removes their watches, sessions, events and delivery
  records. Public source observations remain independent of user accounts.

## 011 — Authenticate with revocable PostgreSQL sessions

Adopted on 2026-12-17 for Stage 2B.

The [account API](../backend/app/auth.py) normalizes email addresses to
lowercase and hashes passwords with Argon2id. Registration returns 409
for a duplicate address, so callers can infer whether an account exists.
Login gives the same 401 response for an unknown email and a wrong password.

Login issues a random 32-byte token and stores its SHA-256 digest in
PostgreSQL. Each session expires after seven days. Signing in again rotates
the current token. Logout revokes only that browser's session. HTTPS uses
a Secure, HttpOnly, SameSite=Strict cookie with a host-only scope. Local
HTTP requires a loopback client and host and uses a separate cookie name.

Writes require a custom header and check the browser Origin when present.
Keep the API same-origin and review this protection before enabling CORS.
Use the current-user dependency and scope watch lookups by owner. Unknown
and inaccessible watches both return 404.

The single-process development server allows five attempts per email per
endpoint and 30 combined attempts per client IP in a one-minute window.
Successful attempts count too. Counters reset on restart. Before scaling
to several workers, move throttling to shared storage and configure trusted
proxy handling for the client address and HTTPS scheme.

## 012 — Manage one reviewed source per watch

Adopted on 2026-12-17 for Stage 2C.

The [watch API](../backend/app/watches.py) accepts a catalogue UUID.
The operator must enable the source and set the boolean `reviewed` flag
in its access policy after review. The catalogue exposes public metadata
and supported conditions while keeping review notes internal. The live
fetcher still checks its own allowlist and DNS answers at connection time.

Preview, creation and edits validate the source, supported rule and minimum
interval. Preview performs no network I/O and saves nothing. Creation saves
the watch and its source mapping in one transaction. Writes lock the watch
row to serialize concurrent edits. A revoked source blocks reactivation
while leaving pause and deletion available to the owner.

## 013 — Commit the check, baseline and events together

Adopted on 2026-12-17 for Stage 2D.

The [persistence service](../backend/app/persistence.py) receives a trusted
check after network I/O. It locks the linked watch inside the caller's
transaction. A public source ID and UTC fetch time identify one observation.
Watches can share that record while retaining independent per-item state.
Conflicting payloads for that shared observation are rejected.

The last processed observation supplies the time used to reject replays.
Failed checks advance that time but preserve usable facts. A versioned
JSON snapshot retains each item's previous outcome and whether an event
already fired. Changing the condition clears those facts while keeping the
time and existing events. The offline CLI continues to use an in-memory
monitor. Scheduling and notification delivery remain separate stages.

## 014 — Schedule one job per source with a unique token per claim

Adopted on 2026-12-17 for Stage 3A.

Each watch mutation that affects scheduling updates its source job in
the same transaction. The fastest active interval sets the cadence,
bounded by the source minimum and measured from the last claim. The last
pause or deletion invalidates any outstanding lease. A paused row retains
the last start time so resuming cannot bypass the minimum interval.

Workers claim one due or expired row using PostgreSQL time and
`FOR UPDATE SKIP LOCKED`. Commit the claim before network I/O. Each
attempt gets a fresh UUID and a 60-second expiry. Complete the job in
the same transaction as its result writes. If the token changed or
expired, let `LeaseLost` roll back that transaction. Recovery requires
no cleanup process because subsequent claims consider expired leases.

Migration 0002 creates missing jobs for active watches on enabled,
reviewed sources. Legacy running jobs return to pending and retain
their original expiry as the earliest possible retry.

## 015 — Share public checks and persist hostname cooldowns

Adopted on 2026-12-17 for Stage 3B.

Claim one source and select active subscriptions due at the claim time.
Use each watch's last processed observation to respect slower intervals.
A failed observation stays eligible for retry. Fetch and parse the exact
reviewed public HTML or RSS URL once after committing the claim. The
worker rejects redirects because each reservation covers one request.
Register the final URL directly after review.

Serialize reservations on a PostgreSQL row per normalized hostname.
Space reservations two seconds apart. A deferred job keeps its previous
start and attempt count. A 429 extends the hostname cooldown, as does
a 503 with a valid Retry-After. Accept delay seconds or an HTTP date.

For transient errors, start with 30 seconds, double each time and add
up to 25% jitter. Respect both the source minimum and any later server
deadline. Stop after five attempts. Access denial and permanent fetch
errors stop immediately. Failed jobs require operator review. Store
only the failure code and deadlines. A successful check clears them.

## 016 — Commit notifications with the worker result

Adopted on 2026-12-17 for Stage 3C.

Run one source check at a time per worker process. Commit the claim before
HTTP. In a fresh transaction, lock still-active linked watches in ID order
and recheck source approval, URL and adapter. This lets users pause or
delete a watch during a fetch without interrupting other subscribers.

For each new event, insert one pending outbox row per verified, enabled
channel owned by the event's user. The event remains visible even with
no channels. The unique event/channel pair prevents duplicate queue
entries. Validate the lease at job completion so a lost lease rolls back
the whole batch. A crash leaves an expiring claim for another worker.
Delivery and rechecking channel eligibility before sending belong to Stage 4.

## 017 — Test recovery across a process boundary

Adopted on 2026-12-17 for Stage 3D.

Start the worker CLI in a subprocess with a temporary PostgreSQL schema.
Replace HTTP with a local file reader in the test process only. Exit
abruptly after flushing the result transaction and before commit so
PostgreSQL handles rollback on disconnect. Verify that another claim
cannot take a live lease, then expire the test lease explicitly to avoid
a minute-long wait. Keep the normal polling loop and hostname cooldown.
The replacement process must rebuild the result from committed state.

## 018 — Preview notifications in a local inbox

Adopted on 2026-12-17 for Stage 4A.

Render the event's stored condition, evidence and UTC observation times
into both plain text and escaped HTML. Keep excerpts near the keyword or
first difference so that a long page still shows the reason for a match.
Omit the comparison when an initial match has no earlier observation.

An explicit preview command replays the offline demo and sends its single
event to a fixed test address. The optional Mailpit Compose service binds
SMTP and the inbox UI to loopback. The preview needs no user data, external
credentials or queue access. SMTP acceptance here verifies local capture.
Channel linking and durable delivery remain separate stages.

## 019 — Require account and destination proof for channel linking

Adopted on 2026-12-17 for Stage 4B.

The signed-in account starts and completes verification. A dedicated
Telegram poller accepts a start token once in a private chat where the
sender and chat IDs match. It returns a separate code to that chat.
Email codes go only to the account address over authenticated STARTTLS.
Clients cannot submit destination IDs or mark a channel verified.

Migration 0004 stores one challenge per account and provider. Persist
only hashes of random tokens and codes, expire them after ten minutes
and replace them on restart of the linking flow. Consume the code and
enable the channel in one transaction. Commit challenges before provider
I/O. After an interrupted Telegram exchange, request a new link.
The API limits requests per account in memory for local development.

## 020 — Reserve an outbox row before delivery

Use the existing attempt counter to identify each claim. While sending,
`next_attempt_at` is a three-minute lease. Claim with SKIP LOCKED, commit,
then recheck ownership, verification and preferences before provider I/O.
Only the current attempt can finish. Disabling a channel marks outstanding
deliveries failed and prevents them from resurfacing on reactivation.

Retry temporary failures with exponential backoff and jitter, respecting
Telegram's retry delay. Stop after five attempts or a permanent rejection.
Reuse an email Message-ID per outbox row. Delivery is at least once when
recovered after provider acceptance, so duplicates are possible.

## 021 — Restore dashboard access from the server session

The React app uses relative API paths through Vite and relies on the
HttpOnly session cookie. Keep credentials out of browser storage. Complete
registration and login as separate requests so the user can retry login
if the account was created but automatic sign-in failed.

Load the current user's watches and the reviewed catalogue together.
Keep watches visible if a source disappears, with its URL hidden.
Refresh on window focus or explicit request and clear the authenticated
view on session expiry. Status counts and search use the same list.

## 022 — Review the validated rule before creating a watch

Use the authenticated source catalogue for available rules and minimum
intervals. The API validates a draft without fetching the source. Show
the returned rule, interval and alert policy before confirmation. Editing
discards the preview, and saving sends only the validated draft fields.

Clear dashboard filters after creation so the new watch is visible.
If a save response is lost, prompt the user to refresh before retrying.
The create endpoint does not accept an idempotency key.

## 023 — Estimate the next check for each watch

Read the last processed observation through the watch's own state.
Another subscriber's check must not advance this timestamp. Project
the first eligible shared poll using the job deadline, source minimum,
host cooldown and individual watch interval. A failed observation stays
eligible for retry. Return no next time for a paused, unavailable,
unscheduled or stopped watch, or while its check is running.

The detail view reads history in pages and displays each event's stored
rule and evidence. Changing a rule can reset the baseline without
rewriting earlier events. Use the existing preview endpoint before
submitting edits and keep the source fixed.

## 024 — Offer account email first and Telegram as an opt-in

Settings shows the signed-in account's email first. A user verifies it
before receiving any messages from their watches. Telegram opens only
on request or when a chat is already linked. Each enabled destination
receives its own copy. Turning off one destination leaves the others
unchanged. There is no automatic fallback to another provider.

The authenticated availability endpoint returns configuration flags only.
Those flags do not measure provider health. Keep codes and Telegram
links in the open dialog and discard them when it closes. The local
browser integration test directs messages to loopback Mailpit only.
