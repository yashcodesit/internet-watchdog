"""Subprocess for the worker recovery test. Never contact a live source."""

import os
import sys
from pathlib import Path

from sqlalchemy import func, select

from app.database import engine
from app.fetcher import Document
from app.models import NotificationOutbox
from app.worker import checks, runner
from app.worker.__main__ import main

CRASH_EXIT = 73


if __name__ == "__main__":
    _, schema, path, mode = sys.argv
    with engine.connect() as conn:
        if conn.scalar(
            select(func.current_schema())
        ) != schema or not schema.startswith("restart_"):
            raise RuntimeError("Worker must use its isolated test schema")

    async def fixture_fetch(url, **kwargs):
        return Document(url, Path(path).read_bytes())

    def crash_before_commit(db, batch, result):
        checks.finish_batch(db, batch, result)
        db.flush()
        if db.scalar(select(func.count()).select_from(NotificationOutbox)):
            # Bypass Python cleanup to exercise PostgreSQL's disconnect rollback.
            os._exit(CRASH_EXIT)

    checks.fetch = fixture_fetch
    if mode == "crash":
        runner.finish_batch = crash_before_commit
    sys.argv = ["app.worker"]
    main()
