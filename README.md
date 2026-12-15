# Internet Watchdog

Stop searching. Let the internet come to you.

## About

Internet Watchdog is an intelligent internet monitoring
application that continuously monitors supported sources
on behalf of users and notifies them when their specified
conditions are met.

## Planned Features

- Public website monitoring
- Background monitoring
- Examination result alerts
- University admission alerts
- Government notice monitoring
- Multi-platform price tracking
- Internship discovery
- Research paper monitoring
- Natural language monitoring instructions
- Authorized private website monitoring

## Technology Stack

- Frontend: React, Vite, Tailwind CSS
- Backend: Python, FastAPI
- Database: PostgreSQL
- Monitoring: HTTPX, Beautiful Soup, Feedparser
- Background Processing: Python Workers
- Browser Automation: Playwright
- AI: Ollama (optional)
- Notifications: Telegram and Email
- Deployment: Docker

## Project Status

Stage 1C adds static HTML, RSS and Atom readers. The HTTPS fetcher still
starts with an empty allowlist. Live monitoring is pending.

With backend dependencies installed, run the adapter and fetcher tests
offline from the repository root.

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_observation.py backend/tests/test_fetcher.py backend/tests/test_adapters.py -q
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

Start the database and API in one terminal.

```powershell
docker compose up -d --wait db
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

Start the frontend in a second terminal from the same repository root.

```powershell
npm.cmd --prefix frontend run dev
```

Open [the local app](http://127.0.0.1:5173) and look for the API version.
Vite forwards `/api/` to FastAPI at [127.0.0.1:8000](http://127.0.0.1:8000/docs).
The page checks the API only. PostgreSQL listens on loopback port 5433 by
default. Change `POSTGRES_PORT` in `.env` if that port is busy.

Press Ctrl+C in each terminal to stop the development servers. Run
`docker compose stop db` to stop PostgreSQL and keep its data.

## Verify the local setup

Keep PostgreSQL and the API running. In a separate PowerShell terminal
at the repository root, run the same checks as CI.

```powershell
backend\.venv\Scripts\ruff.exe check backend
backend\.venv\Scripts\python.exe -m pytest backend -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
```

The frontend test starts its own temporary Vite server. It loads the page
and checks both API metadata and database readiness through the proxy.

- [Liveness](http://127.0.0.1:8000/health/live) returns HTTP 200 while
  FastAPI is responding, even if the database goes offline.
- [Readiness](http://127.0.0.1:8000/health/ready) runs a PostgreSQL query.
  If it returns HTTP 503, check `docker compose ps` and your local `.env`.

## Documentation

- [Master Plan](docs/MASTER_PLAN.md)
- [Architecture Decisions](docs/DECISIONS.md)
- [Development Progress](docs/PROGRESS.md)
