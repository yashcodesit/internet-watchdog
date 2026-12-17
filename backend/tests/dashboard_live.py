"""Opt-in Chrome integration test for the Vite proxy and real session cookies."""

import shutil
import subprocess
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import uvicorn
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.main import app
from app.models import Job, Source, Watch


def test_browser_with_isolated_api(isolated, monkeypatch):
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
        uvicorn.Config(app, host="127.0.0.1", port=8000, log_level="warning")
    )
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 15
        while not server.started:
            assert thread.is_alive() and monotonic() < deadline, (
                "API needs free port 8000"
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
