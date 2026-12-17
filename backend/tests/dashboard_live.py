"""Opt-in Chrome integration test for the Vite proxy and real session cookies."""

import shutil
import subprocess
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import uvicorn
from sqlalchemy.orm import Session

from app.database import get_db
from app.main import app


def test_browser_with_isolated_api(isolated, monkeypatch):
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
    finally:
        server.should_exit = True
        thread.join(timeout=10)
