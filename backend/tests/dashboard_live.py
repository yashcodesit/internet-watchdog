"""Opt-in Chrome integration test for the Vite proxy and real session cookies."""

import asyncio
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from smtplib import SMTP
from threading import Event, Thread
from time import monotonic, sleep

import uvicorn
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth, channels, quick_checks
from app.database import get_db, settings
from app.fetcher import Document
from app.main import app
from app.models import Job, NotificationOutbox, Source, Watch
from app.notifications import delivery, smtp
from app.persistence import process_check
from app.schemas.observation import Item, Observation
from app.worker import checks, runner


def test_browser_with_isolated_api(isolated, monkeypatch):
    run_browser(isolated, monkeypatch)


def test_browser_email_only(isolated, monkeypatch):
    """Requires local Mailpit. No provider credentials or public source access."""
    config = settings.model_copy(
        update=dict(
            smtp_host="127.0.0.1",
            smtp_port=1025,
            smtp_from="alerts@example.test",
            smtp_username="local",
            smtp_password=SecretStr("local"),
            telegram_bot_token=None,
        )
    )

    def local_send(_, message):
        assert str(message["To"]).endswith("@example.org")
        message["From"] = config.smtp_from
        with SMTP("127.0.0.1", 1025, timeout=5) as inbox:
            inbox.send_message(message)

    async def fixture_fetch(url, **kwargs):
        return Document(url, b"<p>Results declared today</p>")

    monkeypatch.setattr(channels, "settings", config)
    monkeypatch.setattr(auth, "settings", config)
    monkeypatch.setattr(smtp, "send", local_send)
    monkeypatch.setattr(checks, "fetch", fixture_fetch)
    stop = Event()

    def monitor():
        while not stop.wait(0.25):
            with Session(isolated) as db, db.begin():
                watch = db.scalar(select(Watch))
                if watch is None:
                    continue
                source = db.scalars(select(Source)).one()
                process_check(
                    db,
                    watch.id,
                    Observation(
                        source_id=source.id,
                        source_url=source.canonical_url,
                        fetched_at=datetime.now(UTC) - timedelta(hours=1),
                        items=(
                            Item(text="Results pending", link=source.canonical_url),
                        ),
                    ),
                )
            assert asyncio.run(runner.run_once(isolated))
            assert delivery.run_once(isolated, config)
            return

    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(monitor)
        try:
            run_browser(isolated, monkeypatch, mailpit=True)
        finally:
            stop.set()
            worker.result()
    with Session(isolated) as db:
        assert db.scalars(select(NotificationOutbox.status)).one() == "sent"


def run_browser(isolated, monkeypatch, mailpit=False):
    async def allow_fixture(url):
        assert url == "https://public.example/admissions"

    async def fixture_page(url, **kwargs):
        await allow_fixture(url)
        return Document(url, b"<p>Admissions now open</p>")

    monkeypatch.setattr(quick_checks, "check_robots", allow_fixture)
    monkeypatch.setattr(quick_checks, "fetch", fixture_page)
    with Session(isolated) as db, db.begin():
        db.add(
            Source(
                canonical_url="https://campus.example/notices",
                adapter="html",
                access_policy={"reviewed": True},
                minimum_interval_seconds=300,
                enabled=True,
            )
        )

    def sessions():
        with Session(isolated, expire_on_commit=False) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    )
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 15
        while not server.started:
            assert thread.is_alive() and monotonic() < deadline, (
                "Isolated API did not start"
            )
            sleep(0.1)
        frontend = Path(__file__).resolve().parents[2] / "frontend"
        subprocess.run(
            [
                shutil.which("node"),
                "--test",
                "tests/smoke.test.js",
                "tests/session.live.js",
            ],
            cwd=frontend,
            env={
                **os.environ,
                "WATCHDOG_TEST_MAILPIT": "1" if mailpit else "0",
                "WATCHDOG_TEST_API_PORT": str(
                    server.servers[0].sockets[0].getsockname()[1]
                ),
            },
            check=True,
            timeout=120,
        )
        with Session(isolated) as db:
            watch = db.scalars(select(Watch)).one()
            assert watch.condition_json == {
                "kind": "keyword_appears",
                "keyword": "Results declared",
            }
            assert watch.interval_seconds == 900
            assert db.scalars(select(Job.status)).one() == "pending"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
