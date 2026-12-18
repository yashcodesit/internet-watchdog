"""Opt-in local measurement. No external requests, delivery or timing thresholds."""

import asyncio
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.fetcher import Document
from app.models import (
    EventRecord,
    NotificationChannel,
    NotificationOutbox,
    ObservationRecord,
    Source,
    User,
    Watch,
    WatchSource,
)
from app.persistence import process_check
from app.schemas.observation import Item, Observation
from app.worker import checks, runner
from app.worker.scheduler import sync_schedule


@pytest.mark.parametrize("trace", [False, True], ids=["timing", "memory"])
def test_shared_check(isolated, monkeypatch, trace):
    count = 25
    url = "https://campus.example/announcements"
    past = datetime.now(UTC) - timedelta(minutes=10)
    with Session(isolated) as db, db.begin():
        source = Source(
            canonical_url=url,
            adapter="html",
            enabled=True,
            access_policy={"reviewed": True},
            minimum_interval_seconds=60,
        )
        db.add(source)
        db.flush()
        initial = Observation(
            source_id=source.id,
            source_url=url,
            fetched_at=past,
            items=(Item(link=url, text="Pending"),),
        )
        for index in range(count):
            user = User(email=f"profile{index}@example.org", password_hash="fixture")
            db.add(user)
            db.flush()
            watch = Watch(
                user_id=user.id,
                interval_seconds=60,
                condition_json={"kind": "keyword_appears", "keyword": "open"},
            )
            db.add(watch)
            db.flush()
            db.add(WatchSource(watch_id=watch.id, source_id=source.id))
            db.add(
                NotificationChannel(
                    user_id=user.id,
                    channel_type="email",
                    destination=user.email,
                    enabled=True,
                    verified_at=past,
                )
            )
            db.flush()
            process_check(db, watch.id, initial)
        sync_schedule(db, source.id)

    request = AsyncMock(return_value=Document(url, b"<p>Applications open</p>"))
    monkeypatch.setattr(checks, "fetch", request)
    if trace:
        tracemalloc.start()
    try:
        start = time.perf_counter()
        cpu = time.process_time()
        assert asyncio.run(runner.run_once(isolated))
        elapsed = time.perf_counter() - start
        used = time.process_time() - cpu
        peak = tracemalloc.get_traced_memory()[1] if trace else None
    finally:
        if trace:
            tracemalloc.stop()
    request.assert_awaited_once()
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(ObservationRecord)) == 2
        assert (
            db.scalar(select(func.count(func.distinct(EventRecord.watch_id)))) == count
        )
        assert db.scalar(select(func.count()).select_from(EventRecord)) == count
        queued = select(NotificationOutbox).where(
            NotificationOutbox.status == "pending"
        )
        assert len(db.scalars(queued).all()) == count
    if peak is None:
        print(f"{count} watches, one poll: wall={elapsed:.3f}s CPU={used:.3f}s")
    else:
        print(f"{count} watches, one poll: traced_peak={peak / 2**20:.2f}MiB")
