"""Exercise the real polling loop across independent Python processes."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    EventRecord,
    Job,
    NotificationChannel,
    NotificationOutbox,
    ObservationRecord,
    Source,
    Watch,
    WatchState,
)
from app.worker.scheduler import claim_due, sync_schedule

BACKEND = Path(__file__).resolve().parents[1]


@contextmanager
def worker(schema, page, mode):
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND),
        "PGOPTIONS": f"-csearch_path={schema}",
    }
    with subprocess.Popen(
        [sys.executable, "tests/fixture_worker.py", schema, str(page), mode],
        cwd=BACKEND,
        env=env,
    ) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)


def wait_for(engine, child, model, expected):
    deadline = time.monotonic() + 45
    with engine.connect() as conn:
        while time.monotonic() < deadline:
            assert child.poll() is None, f"Worker exited with {child.returncode}"
            count = conn.scalar(select(func.count()).select_from(model))
            conn.rollback()
            if count >= expected:
                return
            time.sleep(0.1)
    raise AssertionError(f"Expected {expected} {model.__tablename__} rows, got {count}")


def test_unattended_change_crash_recovery_and_resume(isolated, watches, tmp_path):
    source, first, second = watches
    page = tmp_path / "notices.html"
    page.write_bytes(b"<p>Closed</p>")
    with Session(isolated) as db, db.begin():
        schema = db.scalar(select(func.current_schema()))
        db.get(Source, source).minimum_interval_seconds = 1
        for watch_id in (first, second):
            watch = db.get(Watch, watch_id)
            watch.interval_seconds = 1
            db.add(
                NotificationChannel(
                    user_id=watch.user_id,
                    channel_type="email",
                    destination="test@example.org",
                    verified_at=func.now(),
                    enabled=True,
                )
            )
        sync_schedule(db, source)

    with worker(schema, page, "crash") as child:
        wait_for(isolated, child, WatchState, 2)
        with Session(isolated) as db, db.begin():
            db.get(Watch, second).status = "paused"
            sync_schedule(db, source)
        changed = tmp_path / "changed.html"
        changed.write_bytes(b"<p>Open now</p>")
        changed.replace(page)
        assert child.wait(timeout=45) == 73

    with Session(isolated) as db, db.begin():
        job = db.get(Job, source)
        assert job.status == "running" and job.attempts == 1
        assert claim_due(db) is None
        assert db.scalar(select(EventRecord.id)) is None
        assert db.scalar(select(NotificationOutbox.id)) is None
        baseline = db.get(WatchState, (second, source)).last_processed_observation_id
        # A slow file replacement can allow another unchanged poll after pause.
        for state in db.scalars(select(WatchState)):
            assert state.baseline["items"][0]["item"]["text"] == "Closed"
        # Advance only the test lease. Keep source and host cooldowns intact.
        job.lease_until = db.scalar(select(func.clock_timestamp())) - timedelta(
            seconds=1
        )

    with worker(schema, page, "recover") as child:
        wait_for(isolated, child, EventRecord, 1)
        with Session(isolated) as db, db.begin():
            event = db.scalars(select(EventRecord)).one()
            assert event.watch_id == first
            assert event.evidence["before"]["text"] == "Closed"
            assert event.evidence["after"]["text"] == "Open now"
            assert db.scalars(select(NotificationOutbox.event_id)).one() == event.id
            assert (
                db.get(WatchState, (second, source)).last_processed_observation_id
                == baseline
            )
            db.get(Watch, second).status = "active"
            sync_schedule(db, source)
        wait_for(isolated, child, EventRecord, 2)
        with Session(isolated) as db:
            observed = db.scalar(select(func.count()).select_from(ObservationRecord))
        # One more unchanged poll must not enqueue the same match again.
        wait_for(isolated, child, ObservationRecord, observed + 1)

    with Session(isolated) as db:
        events = db.scalars(select(EventRecord)).all()
        assert sorted(e.watch_id for e in events) == sorted([first, second])
        assert sorted(db.scalars(select(NotificationOutbox.event_id))) == sorted(
            e.id for e in events
        )
