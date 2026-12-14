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
