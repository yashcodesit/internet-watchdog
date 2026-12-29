# Internet Watchdog

[Open Internet Watchdog](https://internet-watchdog.vercel.app/) to monitor
public pages, compare prices and review changes in one dashboard.

## First monitor

Use **New search → Website** to check a public page before creating a
monitor. Leave the phrase blank, confirm permission and choose **Check
whole page**. The summary shows the public content that could be read,
including text, links, images, controls and structured product data when
available. A direct public JSON endpoint can be checked the same way.
The preview does not create a watch or change a scheduled baseline.

1. Create an account and choose **New monitor**. Enter a public HTTPS URL
   that you have permission to check. Custom pages support intervals of
   15 minutes or longer.
2. Preview the rule and create the watch. The first successful website
   check sets the baseline. Later checks record changes. Use **Check now**
   to inspect a page between scheduled runs.
3. Open the bell for the latest 30 matches. Choose **Unread only** to
   focus on new alerts. Opening an alert marks it read and opens the
   monitor. Read status follows your account across devices. If a sync
   fails, refresh the inbox to retry.
4. The visible dashboard updates active monitor counts and the inbox
   every minute. This reads saved results without triggering extra visits
   to monitored sites. Open **Details** for the next check and history.

## Shopping

Choose **Shopping**, enter a model and budget, then choose **Find products**.
Use **Public pages only** with INR to skip third-party shopping APIs and
saved offers. The app checks Amazon India, Flipkart, Croma and Smartprix.
Filter by budget or sort by price. Open a listing to buy, or set a watch
for an above-budget offer. Confirm the variant and checkout price.

Prices can come from a product page, a store's current search listing
or a comparison service. Search listing prices have unconfirmed stock.
Smartprix offers are labeled separately and open through the comparison
service. A price from one source is never assigned to a different
retailer's direct link. Only priced offers are included in budget sorting.

Public page extraction can miss content loaded by JavaScript or blocked
by a retailer. A link without a current price is shown separately.
Scheduled checks require a readable source. Private and login-only pages
are outside this release.

## Technology Stack

- Frontend: React, Vite, Tailwind CSS
- Backend: Python, FastAPI
- Database: PostgreSQL
- Monitoring: HTTPX, Beautiful Soup, Feedparser
- Background Processing: Python Workers
- Browser Automation: Playwright
- Alerts: in-app inbox, optional SMTP and Telegram transports
- Hosting: Vercel and Supabase PostgreSQL, with Docker for local use

## Project Status

The [hosted release](deploy/vercel/README.md) passed the 24-hour check
with 192 successful readings. It uses in-app alerts.
External email and Telegram are disabled in production. Email verification
and delivery are tested with Mailpit. See the [release checks](docs/RELEASE_CHECKS.md),
[release tracker](docs/PROGRESS.md) and [Docker recovery guide](docs/PRODUCTION.md).
Email password recovery requires a configured sender. Until then,
keep your login in a password manager.

### Review official notice candidates

The [registry](backend/app/notice_registry.py) documents CBSE, NTA, JEE Main,
JoSAA and Press Information Bureau endpoints. After database setup and
migrations, optionally import the records from the repository root.

```powershell
Push-Location backend
try { .\.venv\Scripts\python.exe -m app.notice_registry } finally { Pop-Location }
```

The command only adds missing URLs as disabled rows. It leaves existing
policies unchanged and makes no requests to publishers. New records stay
hidden from **New monitor**. The three-hour interval is a placeholder.
Each policy records the exact scope, robots findings, terms, rate guidance,
redirect restrictions and outstanding issues.

Before enabling any candidate, verify a stable direct URL, polling and
reuse permissions, publisher limits and adapter behavior on saved examples.
Record that evidence and the actual interval before setting both
`access_policy.reviewed` and `enabled` to true. Limit monitoring to public
announcements. Exclude login forms, roll numbers and personal results.

### Test result declarations offline

Run `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_notices.py -q`
from the repository root. The tests simulate CBSE list entries and NTA
table rows in English. They never contact either publisher or open linked
documents. The first successful check establishes a baseline. A new
declaration or a change from a scheduled notice to a declaration can then
trigger an event. Dates, speculation and unrelated notices do not qualify
in the test cases.

The [historical fixtures](backend/tests/fixtures/notice_sources.md) use
short excerpts from two publisher documents in simulated HTML layouts.
For results, a consecutive academic year range such as 2025–26 matches
the ending year. A paper number alone cannot satisfy a session filter.
Unrecognized layouts or multiple document links in one row cause a failed
check and preserve the last usable comparison.

The `result_declared` and `admission_open` rules require the `official_notice` adapter on a
reviewed, enabled board. Both boards remain disabled. The parser uses
headline patterns and has not been verified on live layouts. The registry
import preserves existing rows, so earlier imports retain their original
adapter until explicitly updated during operator review.

For either rule, supply an optional exam or programme name, four-digit
year and numbered session. Every supplied filter must match the same
notice. Blank fields leave that dimension unrestricted. For example,
this condition watches for an opening in one CUET application cycle.

```json
{"kind":"admission_open","exam":"CUET UG","year":2027,"session":2}
```

The name matches consecutive words regardless of case and punctuation.
The matcher recognizes Class X and XII as Class 10 and 12 and sessions
I–IV as 1–4. It ignores common publication dates when matching years.
If a required year or session is missing, the watch skips the notice.
These English patterns can miss unfamiliar wording. Custom website
watches continue to use the generic page rules.

## Run the offline monitoring demo

From the repository root in PowerShell, install the locked backend
dependencies and run the demo. Docker and database credentials are
unnecessary for this example.

```powershell
uv sync --project backend --locked
Push-Location backend
try { .\.venv\Scripts\python.exe -m app.demo } finally { Pop-Location }
```

The demo reads two local HTML files as successive versions of the same
notice page. The initial page contains the words “Results declared” inside
a script. Only the visible announcement in check 4 triggers an event.

| Check | Input | Events |
| --- | --- | --- |
| 1 | Initial notice | 0 |
| 2 | Unchanged notice | 0 |
| 3 | Simulated fetch failure | 0 |
| 4 | Visible results announcement | 1 |
| 5 | Same announcement again | 0 |

The example URL and timestamps are fixed. The demo makes no network
requests and sends no notifications.

With backend dependencies installed, run the monitoring engine tests
offline from the repository root.

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_observation.py backend/tests/test_fetcher.py backend/tests/test_adapters.py backend/tests/test_evaluator.py backend/tests/test_monitor.py -q
```

For example, this [condition](backend/app/evaluator/conditions.py) matches
an available item priced strictly below ₹50,000. A price of ₹50,000 fails
the comparison. Missing stock information leaves the outcome unknown.

```json
{
  "kind": "numeric_threshold",
  "operator": "lt",
  "threshold": "50000",
  "currency": "INR",
  "require_in_stock": true
}
```

## Run locally on Windows

Use PowerShell from the repository root with uv, Node.js 24 LTS and
Docker Desktop running Linux containers. The backend uses Python 3.12.
uv downloads it if needed and creates `backend/.venv`.

Run this setup once. Keep the generated password in the ignored `.env`
file. PostgreSQL uses it when it first initializes the data volume.

```powershell
if (!(Test-Path .env)) {
    $password = [guid]::NewGuid().ToString("N")
    (Get-Content .env.example) -replace '^POSTGRES_PASSWORD=$', "POSTGRES_PASSWORD=$password" | Set-Content -Encoding ascii .env
}
uv sync --project backend --locked
npm.cmd --prefix frontend ci
```

Start PostgreSQL, apply pending migrations and run the API in one terminal.
The migration command uses the same local settings as the API and is safe
to repeat when the schema is already current.

```powershell
docker compose up -d --wait db
backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

Start the frontend in a second terminal from the same repository root.

```powershell
npm.cmd --prefix frontend run dev
```

Open [the local app](http://127.0.0.1:5173). Select **Create account**
and enter your email and an 8–20 character password. Enter the same
password in **Confirm password**. Registration
signs you in. Returning users can sign in with the same credentials.
The dashboard restores your session on reload. Use **Refresh** to load
recent updates or **Sign out** to end the session.

New accounts start with an empty watch list. Select **New monitor** to
choose an enabled source or enter a custom website, even with an empty catalogue.
Vite forwards `/api/` to FastAPI at [127.0.0.1:8000](http://127.0.0.1:8000/docs).
PostgreSQL listens on loopback port 5433 by
default. Change `POSTGRES_PORT` in `.env` if that port is busy.

Press Ctrl+C in each terminal to stop the development servers. Run
`docker compose stop db` to stop PostgreSQL and keep its data.

## Try the account API

After starting the database and API, open [FastAPI docs](http://127.0.0.1:8000/docs)
in one browser tab. Use **Try it out** and set the `X-Watchdog-Request`
header to `1` on every POST. Use a test account and a unique password
of 8–20 characters. Registration and login accept JSON with `email`
and `password` fields. The browser checks confirmation locally. Existing
accounts can still sign in with previously accepted longer passwords.

| Request | Expected result |
| --- | --- |
| `POST /auth/register` | 201 with the new account ID and email |
| `POST /auth/login` | 200 and a seven-day session cookie |
| `GET /auth/me` | 200 with the signed-in account |
| `POST /auth/logout` | 204 and removal of the current session |
| `GET /auth/me` again | 401 after logout |

Use the same host throughout. Browser clients on the Vite server can use
`/api/auth/...` through its proxy. Only loopback development supports HTTP.

## Dashboard and search history

Choose **New search** or jump directly to **Website**, **Shopping**,
**Image search** or **Shop by image**. For photo shopping, open Lens using
a public photo URL or select a photo on Google Images. Bring the product
name or retailer link back to compare prices and set up a monitor.

**Recent searches** keeps up to 30 distinct searches per account from
migration 0007 onwards. Reopening a search fills the form without running
it. Photos and image URLs are omitted, along with store or website links
containing query parameters or fragments. Remove individual entries or
clear the list without changing your price graphs or monitors.

**My monitors** lists saved rules, websites, creation dates, schedules
and status. Open **Details** for checks and events.

## Search by keyword, product or image

Sign in and select **New search**. Choose **Keyword**, paste a public
HTTPS link and enter a phrase. **Check now** tests the current title and
static text. A scheduled keyword watch alerts on a new appearance.
You can also open a web search for the phrase without submitting the page.

Choose **Image** to search Wikimedia Commons by description. The browser
sends the description directly to Commons and displays up to 12 matches.
Open the file page to check attribution and licensing. **Check product
prices** copies your description into the product form for editing.

For reverse image search, paste a public HTTPS image URL without private
parameters and open **Google Lens**, or follow the photo link to Google
Images and select its camera to upload a file there. Google receives the
image or URL. Watchdog does not store photos or schedule image searches.
Run the optional live thumbnail check with `TEST_COMMONS=1` in the
environment when running the frontend browser tests.

Under **Product price**, enter your desired price in INR, USD or GBP.
An exact match comes first, followed by the closest prices on either side.
The cheaper offer wins a tie. For an expensive listing choose **Watch for
a price drop** to review an alert at or below your target. Switch the
comparison to **Below** for a strict limit.
Paste a direct product link or compare up to five links, one per host.
Prices at the limit qualify. Each page needs a single structured JSON-LD
offer in the selected currency. Check the exact variant, stock, delivery
fees and taxes yourself. Click **Set up watch** on a direct result to
review the prefilled rule and confirm scheduled monitoring.

Direct checks use the same site restrictions as custom watches. They share
a host cooldown with the worker and allow ten checks per account per minute
on one API process. They create no watch, event or notification.

For product discovery, enter a product description, brand or model without links. **Find products**
and **Refresh prices** request current listings.
INR searches send the product name to the public WooCommerce Store APIs at
maxstores.in, sevensense.in, www.designinfo.in and neuralsystemsindia.com.
They also match the name against Croma and Smartprix catalogue URLs, cached
for six hours. Selected categories include phones, laptops, TV and audio.
Each search reads up to three matching product pages from each index. Croma
coverage also includes selected SKU links where its index only lists product
families. Flipkart searches use its public catalogue and check up to three matching
product pages for in-stock INR offers. Buy links go to those exact pages.
Smartprix results for Amazon and Flipkart are excluded. Other comparison
listings use **View offer**. Prices are read on demand and may vary by location.

Without API credentials the app tries Amazon India's public search and up to
three product pages per query. Amazon and Flipkart discovery work across
categories, including books, shoes, home goods and electronics. The server
remembers matching listing IDs and titles per account and search in a bounded
in-memory cache for up to 24 hours after discovery. Previously known Galaxy
SKU links are also available. Refresh always requests prices again.
Only an in-stock primary Amazon offer with
a matching title and selected ASIN can supply a price. If the price cannot
be verified, the product link appears separately without a watch or price
history reading. Flipkart also shows links for unpriced listings. When no
product link can be verified, **Search Amazon** or **Search Flipkart** opens the
retailer search for that query. Public pages can be blocked or change format.

The optional Amazon Associates integration requires [Creators API access](https://affiliate-program.amazon.in/creatorsapi/docs/en-us/get-started/using-curl)
and Amazon’s agreement to allow a price tracking site under its
[participation requirements](https://affiliate-program.amazon.in/help/operating/participation/).
After approval, set `AMAZON_CLIENT_ID`, `AMAZON_CLIENT_SECRET` (version 3.2),
`AMAZON_PARTNER_TAG` and `AMAZON_TRACKING_APPROVED=true` in the backend
`.env` and restart the API. Never commit credentials. Amazon Buy links
use the returned amazon.in product URL with the matching ASIN and partner tag.
This integration covers on-demand
shopping results. Scheduled watches still depend on public page access.

Buy opens the listing without placing an order. Above budget, **Set up watch**
also opens a price alert form. For indirect links, paste the final retailer
URL. Scheduled checks require public, accessible structured offers. Some retailers including Croma may block the scheduled reader even when search returns a price.

The budget stays local. Results show the nearest matching listing
from each responding seller first, followed by additional variants. Retailers
may cache listings. Confirm the exact model and checkout price on their sites.
A search with no fresh matches falls back to clearly marked saved readings
from up to 250 recent listings. For Google Shopping in
USD and GBP searches, an operator can set `SERPAPI_KEY` in the backend
environment and restart the API. This sends the product query and market
to [SerpApi](https://serpapi.com/google-shopping-api) and can consume paid
quota. Configure provider spending controls first. Searches are limited
to three per account and twelve total per minute per API process.
The app includes the ten closest offers, additional sellers up to 20 offers, and the nearest on each side
if either would otherwise be missing. A merchant URL prefills the watch.
For a Google Shopping link, open the offer and paste the final store URL.
Only confirmed watches run scheduled checks.

Migration 0006 adds account-specific price graphs. Direct comparisons,
shopping results and scheduled product checks save up to 60 readings per
listing and currency. The first price is a single point. Use the slider
to inspect dates and prices. Direct listings use the exact store URL.
Shopping pages use the seller and product ID or title, so their history
is separate from a later direct watch. Prices exclude checkout adjustments.
Price history belongs to the account and can outlive a deleted watch.

## Open Internet Watchdog

The [landing page](http://127.0.0.1:5173/#home) shows sample alerts.
Choose **Get started** to sign in or create an account. A saved session opens
the [dashboard](http://127.0.0.1:5173/#dashboard) directly. Switch between
**Overview**, **Monitors** and **Search history** from the header.

## Monitor a website without a keyword

Paste a public HTTPS page in **Monitor a website** and select **Monitor
changes**. Review the interval and confirm permission. The first successful
check establishes a baseline. Open **Details** for the latest comparison, a short
excerpt and counts of page elements. The dashboard shows whether the last
check detected changes, including when repeat alerts are disabled. Failed
checks leave the previous successful reading in place. **Check now** previews changes without advancing the scheduled baseline.
The same summaries appear in alerts for configured destinations.

Each URL covers one public page. The monitor compares the page title, description,
static text, links, image and media references, and form controls. It ignores
markup-only edits, scripts, styling, form values and query strings or fragments
on linked assets. It does not fetch those assets or crawl linked pages.
An image replaced at the same URL can go undetected. The first reading after
upgrading establishes the reference for newly tracked elements. A new website
monitor also checks price and stock for a single structured offer by default.
Uncheck that option to skip structured offer comparisons.

For data updates, supply a public JSON URL directly. Object keys are sorted,
so reordering keys alone won't trigger a change. For example, a change to
`seatsAvailable` can appear as **Seats available · 12 → 8**. Responses are
limited to 2,000 fields and 12 levels of nesting. Use only public data you
have permission to store. The worker does not discover hidden endpoints,
read private databases, run JavaScript or sign in. Content changes such as
timestamps can trigger a report even when the main announcement is unchanged.

## Create a watch

1. Select **New monitor** and choose a source or **Enter website URL**. The form shows the rules
   supported by that source and the shortest allowed check interval.
2. Choose a keyword or phrase to match in the title or text, or watch
   for text changes. Enter a whole number and select the time unit.
3. Leave **Alert again on future matches** checked for repeated changes.
   Clear it to record only the first match per item.
4. Select **Preview rule**. This validates the settings without fetching
   the source or scheduling a job. Use **Edit rule** to make changes.
5. Select **Create watch** to save the reviewed settings. The watch
   appears in the dashboard immediately. Run the background worker to
   perform the first check and establish the baseline.

### Custom websites

Use the final public HTTPS address of a static page you are allowed to
monitor. Never include tokens or personal data. Custom watches use a
15-minute minimum interval. Each subscription has its own rule. The same
URL shares a source and schedule across subscribers. The catalogue only
lists custom addresses while you have a watch on them. Source records
and observations can remain in the database after deletion.

- **A keyword appears** matches a newly present phrase such as “Admissions
  open”. A phrase alone cannot verify an exam result or distinguish a
  forecast from a declaration.
- **Whole page changes** compares published information as described above.
- **Price reaches a target** compares the published price in your selected
  currency and can require availability. **Stock availability changes**
  monitors the selected stock state. Both require one JSON-LD Product with
  a single Offer. Check **Details** for missing data or currency mismatches.
  No currency conversion, variant selection or discount calculation is performed.

Use authenticated `POST /websites/preview` and `POST /websites` with the
usual watch fields, replacing `source_id` with `url` and `authorized: true`.
Preview validates settings offline. The worker checks robots.txt before
each custom fetch. It rejects redirects, nonpublic addresses and restrictive
or unsupported robots rules. Missing robots files (404/410) use the
subscriber's permission confirmation. Held notice sites stay unavailable.
The worker cannot sign in, solve challenges or run scripts.

## Inspect and manage a watch

Star a watch to pin it above the others. Pins are specific to your account and browser. Sort by creation date, interval, website or rule within the pinned and unpinned groups.

**Watch details** shows a live countdown to the estimated next check. Use **Refresh details** to reload saved information without fetching the website.

Choose **Check now** for a fresh reading between scheduled checks, even while paused. The dashboard keeps the last five successful manual results per watch in memory until you clear them, edit the watch, reload or sign out. A manual check does not send alerts, change the scheduled check count, replace the comparison baseline or reset the timer. A site-wide cooldown or a server retry request may delay access.

Select **Details** on a dashboard row to see the monitoring status,
last processed check and estimated next check in your local time zone.
Use the refresh icon to update this view. A scheduled time can pass if
the worker is offline. Shared-source polling, retries and host cooldowns
can affect the actual check time.

Expand an event to compare its earlier and later evidence and open the
original source. Use **Older** and **Newer** to page through history.

- **Pause** stops checks for this watch. Other watches can continue
  monitoring the same source. **Resume** restores scheduling.
- **Edit** lets you preview and save a rule, interval or repeat-alert
  change. Changing the rule resets comparisons and keeps event history.
  To monitor another source, create a separate watch.
- **Delete** requires confirmation. It permanently removes the watch,
  its events and its queued alerts.

## Manage watches through the API

Sign in first. Send the session cookie on all requests and
`X-Watchdog-Request: 1` on POST, PATCH and DELETE. Start with
`GET /sources` to find a reviewed source, its supported conditions and
minimum interval. An empty list means no sources are available yet.
The [watch API tests](backend/tests/test_watches.py) exercise the full
workflow using temporary sources without granting any live network access.

For a source that supports keyword matching, replace the example UUID
with its catalogue ID and choose an interval at least as large as its minimum.
Send the following JSON to `POST /watches/preview` to validate the draft.
Preview returns the normalized settings and source details without
contacting the site. To save it, send the same original draft to
`POST /watches`.

```json
{
  "source_id": "00000000-0000-0000-0000-000000000001",
  "condition": {"kind": "keyword_appears", "keyword": "Results declared"},
  "interval_seconds": 3600,
  "alert_policy": {"rearm": true}
}
```

| Request | Result |
| --- | --- |
| `GET /watches` | Your saved watches, newest first |
| `GET /watches/{id}` | One watch, or 404 if unavailable to you |
| `GET /watches/{id}/events` | Your event history, newest records first |
| `PATCH /watches/{id}` | Edit the condition, interval, alert policy or status |
| `DELETE /watches/{id}` | Delete your watch and its source mapping |

Use `{"status":"paused"}` to pause or `{"status":"active"}` to resume.
The source stays fixed for each watch. HTML and RSS currently support
`keyword_appears` and `text_changed`. Custom HTML pages also support
`numeric_threshold` and `stock` for structured offers.

## Persistent monitoring

The [storage service](backend/app/persistence.py) accepts a trusted check
result after fetching and parsing. It reloads the watch's baseline and
writes the observation, updated state, event evidence and pending
notifications in one transaction.
Use it from backend code with a validated `check` and the linked `watch_id`.

```python
from sqlalchemy.orm import Session
from app.database import engine
from app.persistence import process_check

with Session(engine) as db, db.begin():
    decision = process_check(db, watch_id, check)
```

The event history endpoint accepts `limit` (default 25, maximum 100) and
`offset` (default 0). Each record includes its ID, creation time and
evidence with the original condition, URL, observation time and item facts.
Changing the condition resets comparisons and keeps existing history.
Deleting the watch also deletes its state and events.

Run the restart and replay tests with PostgreSQL running. The tests use
temporary schemas and require permission to create schemas in the local
development database. The offline demo above remains database-free.

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_persistence.py -q
```

The owner-only `GET /watches/{watch_id}/details` endpoint returns the
watch, reviewed source metadata when available, scheduling state,
total checks (`check_count`), last check time, last check error and estimated next check.
Each watch counts the results it processes, including the first baseline and
failed checks. Paused watches and duplicate results do not add to the count.
Migration 0005 counts the last recorded check for existing watches. Earlier
per-watch totals cannot be reconstructed from shared source observations.

## Job scheduling

Apply migrations through `0004` with the startup commands above. An active watch
creates a pending job for its source. The first check is due immediately.
Pausing or removing the last active watch pauses the job. Later checks
respect the source's minimum interval.

The [scheduler](backend/app/worker/scheduler.py) grants one worker a
60-second lease. If it stops, another claim can recover the expired job
once the minimum interval has elapsed. Tests use isolated PostgreSQL
schemas and do not contact websites.

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_scheduler.py -q
```

## Run the background worker

With PostgreSQL running, open another PowerShell terminal at the repository
root. Keep this process running to monitor sources while the dashboard is closed.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.worker
```

Press Ctrl+C to stop. Add `--once` to poll once and exit. Each process
checks one source at a time and waits two seconds after an idle poll.
The worker can contact enabled catalogue sources and authorized custom pages with active
watches. It rejects redirects, so register the final HTTPS URL directly.
An empty catalogue leaves the worker idle.

Each match appears in event history even if the owner has no eligible
channels. Outbox entries stay pending until a sender processes them.

### Verify unattended monitoring and crash recovery

From the repository root, with PostgreSQL running, run the worker tests.
They need no dashboard, API server or live website.

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_worker.py backend/tests/test_worker_recovery.py -q
```

The recovery test changes a temporary HTML file while the worker polls.
It deliberately exits the first worker before commit, expires the lease
in an isolated schema and starts a replacement. The test checks that a
paused watch waits for resume and each watch gets exactly one event and
one pending notification, even after another poll of the unchanged file.

## Preview a notification in Mailpit

After creating `.env` and installing backend dependencies as described above,
run these commands from the repository root. Only Docker and the backend
environment are needed. Mailpit runs separately from the database.

```powershell
docker compose up -d --wait mailpit
Push-Location backend
try { .\.venv\Scripts\python.exe -m app.notifications.mailpit } finally { Pop-Location }
```

Open the [local Mailpit inbox](http://127.0.0.1:8025) and select the
“Results declared” message. Compare its HTML and text views. Both show
the earlier notice, the announcement, the source link and the fixture's
UTC observation time. The preview uses the same check sequence as the
offline demo and sends one message to `preview@example.test` via
`127.0.0.1:1025`. It never reads or updates the notification outbox.

Stop the optional inbox with `docker compose stop mailpit`. The inbox is
temporary. To run the template and sender tests without Docker, use
`backend\.venv\Scripts\python.exe -m pytest backend/tests/test_notifications.py -q`.

## Link a notification channel

Open **Settings** in the dashboard header or **Manage alerts** after
creating a watch. Under **Email**, select **Send verification code**.
Check the inbox for your account address, paste the code within ten
minutes and select **Verify email**. Resending replaces the previous code.

Email works on its own. To receive a second copy in Telegram, expand
**Telegram**, select **Connect Telegram**, open the bot and press Start.
Paste the private chat code in Settings and select **Verify Telegram**.
Each verified destination has an independent switch. Disconnecting a
destination removes its queued notifications. Neither action affects
other destinations or the dashboard's event history.

### Email setup for operators

Apply migration `0004`. Set only the relevant variables from
`.env.example` in the ignored `.env` file and restart the API after changes.
Keep all tokens, links and verification codes private. The API returns
503 for a provider without configuration.

Set `SMTP_HOST`, `SMTP_PORT` (default 587), `SMTP_FROM`, `SMTP_USERNAME`
and `SMTP_PASSWORD` for a provider supporting authenticated STARTTLS.
The API requires a trusted TLS certificate before sending credentials.
Email verification uses the signed-in account's registered address.
The Mailpit preview command remains independent of these settings.

### Optional Telegram setup

Use a dedicated bot created through [BotFather](https://t.me/BotFather).
Set `TELEGRAM_BOT_USERNAME` without the @ and `TELEGRAM_BOT_TOKEN`.
Run one [long poller](https://core.telegram.org/bots/api#getupdates)
for that bot, with no webhook enabled. From the repository root, run

```powershell
Push-Location backend
try { .\.venv\Scripts\python.exe -m app.notifications.telegram } finally { Pop-Location }
```

The poller checks the bot identity at startup. Keep it running during
linking. The [Telegram start link](https://core.telegram.org/bots/features#deep-linking)
opens a private chat and passes the one-time token to the bot.

### Verify and manage links through the API

Use the same signed-in session and send `X-Watchdog-Request: 1` on writes.

1. Send `{"channel_type":"email"}` or `{"channel_type":"telegram"}` to
   `POST /channels`. For Telegram, open the returned `start_url` and press
   Start. For email, check your inbox. These actions send a verification code.
2. Within ten minutes of the initial request, submit
   `{"channel_type":"email","code":"PASTE_CODE_HERE"}` to
   `POST /channels/verify`, using `telegram` for the Telegram flow.
   If a code fails to arrive, request a fresh link. It replaces the old one.
3. Use `GET /channels` to see your verified destinations. Use
   `DELETE /channels/{channel_id}` to unlink a destination. This also
   removes its outbox rows and cancels any outstanding link of that type.

Send `{"enabled":false}` to `PATCH /channels/{channel_id}` to stop alerts.
This cancels queued deliveries. A provider request already in progress
may still arrive. Use `true` to resume future alerts.

## Deliver queued alerts

Configure at least one provider and run this separate process from the
repository root. It can send real messages to verified destinations.

```powershell
Push-Location backend
try { .\.venv\Scripts\python.exe -m app.notifications.delivery } finally { Pop-Location }
```

Use `--once` for a single poll. Missing providers leave their alerts queued.
Temporary failures retry up to five total attempts. A provider may accept
a message just before a crash, so a recovery attempt can deliver it twice.

To test locally, start Mailpit and PostgreSQL and run
`backend\.venv\Scripts\python.exe -m pytest backend/tests/mailpit_delivery.py -q`.
This opt-in test uses an isolated schema, reads the verification code from
Mailpit, then checks the queued alert in the same local inbox.

## Verify the local setup

Keep PostgreSQL and the API running. In a separate PowerShell terminal
at the repository root, run the same checks as CI.

```powershell
backend\.venv\Scripts\ruff.exe check backend
backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini check
backend\.venv\Scripts\python.exe -m pytest backend -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
```

The frontend test starts its own temporary Vite server. It loads the page
and checks both API metadata and database readiness through the proxy.

With Google Chrome installed, run `npm.cmd --prefix frontend run test:ui`
after the production build. These Playwright tests use simulated accounts
and watches at desktop and phone widths. For a real session check, leave
PostgreSQL running and run
`backend\.venv\Scripts\python.exe -m pytest backend/tests/dashboard_live.py::test_browser_with_isolated_api -q`.
This starts temporary servers on dynamically assigned loopback ports, creates a test
account and source in an isolated schema, and checks login, preview,
watch creation, persistence across reload and logout.

For the full email-only test, also start `docker compose up -d --wait mailpit`
and run `backend\.venv\Scripts\python.exe -m pytest backend/tests/dashboard_live.py::test_browser_email_only -q`.
This captures the verification code and a worker-generated alert in
local Mailpit using a temporary source. Telegram is disabled for this test.

- [Liveness](http://127.0.0.1:8000/health/live) returns HTTP 200 while
  FastAPI is responding, even if the database goes offline.
- [Readiness](http://127.0.0.1:8000/health/ready) runs a PostgreSQL query.
  If it returns HTTP 503, check `docker compose ps` and your local `.env`.

## Documentation

- [Master Plan](docs/MASTER_PLAN.md)
- [Architecture Decisions](docs/DECISIONS.md)
- [Development Progress](docs/PROGRESS.md)
