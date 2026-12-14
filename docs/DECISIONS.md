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
