import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.adapters.base import observe
from app.adapters.notices import NoticeAdapter
from app.fetcher import Document, FetchError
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
from app.persistence import process_check
from app.schemas.observation import CheckContext, Item, Observation
from app.worker import checks, runner

URL = "https://campus.example/notices"


@pytest.fixture
def ready(isolated, watches, monkeypatch):
    from app.worker.scheduler import sync_schedule

    source, first, second = watches
    with Session(isolated) as db, db.begin():
        baseline = Observation(
            source_id=source,
            source_url=URL,
            fetched_at=db.scalar(select(func.clock_timestamp())) - timedelta(minutes=5),
            items=(Item(text="Closed", link=URL),),
        )
        for watch_id in (first, second):
            process_check(db, watch_id, baseline)
        for index, (watch_id, enabled) in enumerate(
            [(first, True), (first, True), (first, False), (second, True)]
        ):
            db.add(
                NotificationChannel(
                    user_id=db.get(Watch, watch_id).user_id,
                    channel_type="email",
                    destination=f"test{index}@example.org",
                    enabled=enabled,
                    verified_at=datetime.now(UTC),
                )
            )
        sync_schedule(db, source)
    request = AsyncMock(return_value=Document(URL, b"<p>Open now</p>"))
    monkeypatch.setattr(checks, "fetch", request)
    return request


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_release_queues_one_email_for_the_matching_class(
    isolated, watches, monkeypatch
):
    from app.worker.scheduler import sync_schedule

    fixtures = Path(__file__).parent / "fixtures"
    url = "https://www.cbse.gov.in/cbsenew/cbse.html"
    source_id, senior, junior = watches
    with Session(isolated) as db, db.begin():
        source = db.get(Source, source_id)
        source.adapter = "official_notice"
        source.canonical_url = url
        start = db.scalar(select(func.clock_timestamp())) - timedelta(minutes=10)
        for watch_id, exam in [(senior, "Class 12"), (junior, "Class 10")]:
            watch = db.get(Watch, watch_id)
            watch.condition_json = dict(kind="result_declared", exam=exam, year=2026)
            db.add(
                NotificationChannel(
                    user_id=watch.user_id,
                    channel_type="email",
                    destination=f"{watch_id}@example.org",
                    enabled=True,
                    verified_at=start,
                )
            )
        sync_schedule(db, source_id)
        planned = (fixtures / "cbse_scheduled.html").read_bytes()
        for index, body in enumerate(
            [
                planned.replace(b"will be declared tomorrow", b"calendar"),
                planned.replace(b"XII results", b"XII 2026 results"),
            ]
        ):
            context = CheckContext(
                source_id=source_id,
                source_url=url,
                fetched_at=start + timedelta(minutes=index),
            )
            check = observe(NoticeAdapter(), context, body)
            assert isinstance(check, Observation)
            for watch_id in (senior, junior):
                assert not process_check(db, watch_id, check).events
        assert count(db, NotificationOutbox) == 0
    request = AsyncMock(
        return_value=Document(url, (fixtures / "cbse_2026_release.html").read_bytes())
    )
    monkeypatch.setattr(checks, "fetch", request)
    assert asyncio.run(runner.run_once(isolated))
    request.assert_awaited_once_with(
        url, allowed_urls=frozenset({url}), follow_redirects=False
    )
    with Session(isolated) as db:
        event = db.scalars(select(EventRecord)).one()
        delivery = db.scalars(select(NotificationOutbox)).one()
        assert event.watch_id == senior
        assert event.evidence["after"]["notice_status"] == "declared"
        assert delivery.event_id == event.id and delivery.status == "pending"
        assert delivery.user_id == db.get(Watch, senior).user_id


def test_worker_commits_per_owner_deliveries_once(isolated, watches, ready):
    assert asyncio.run(runner.run_once(isolated))
    assert not asyncio.run(runner.run_once(isolated))
    ready.assert_awaited_once()
    with Session(isolated) as db, db.begin():
        assert count(db, ObservationRecord) == 2
        assert count(db, EventRecord) == 2
        assert count(db, NotificationOutbox) == 3
        for delivery in db.scalars(select(NotificationOutbox)):
            event = db.get(EventRecord, delivery.event_id)
            channel = db.get(NotificationChannel, delivery.channel_id)
            assert event.user_id == channel.user_id == delivery.user_id
            assert (
                channel.enabled
                and delivery.status == "pending"
                and delivery.attempts == 0
            )
        assert db.get(Job, watches[0]).status == "pending"
        latest = db.scalar(
            select(ObservationRecord).order_by(ObservationRecord.fetched_at.desc())
        )
        for watch_id in watches[1:]:
            assert (
                process_check(
                    db, watch_id, Observation.model_validate(latest.normalized_data)
                ).skipped
                == "stale"
            )
        assert count(db, NotificationOutbox) == 3


def test_lost_lease_rolls_back_events_outbox_and_state(isolated, watches, ready):
    def replace_lease(*args, **kwargs):
        with Session(isolated) as db, db.begin():
            job = db.get(Job, watches[0], with_for_update={"nowait": True})
            assert job.status == "running"
            job.lease_token = uuid4()
        return Document(URL, b"<p>Open now</p>")

    ready.side_effect = replace_lease
    assert asyncio.run(runner.run_once(isolated))
    with Session(isolated) as db:
        assert count(db, ObservationRecord) == 1
        assert count(db, EventRecord) == count(db, NotificationOutbox) == 0
        assert db.get(Job, watches[0]).status == "running"
        baseline = db.scalar(select(ObservationRecord.id))
        assert all(
            state.last_processed_observation_id == baseline
            for state in db.scalars(select(WatchState))
        )


def test_deleted_subscriber_does_not_discard_other_results(isolated, watches, ready):
    def remove_watch(*args, **kwargs):
        with Session(isolated) as db, db.begin():
            db.delete(db.get(Watch, watches[1]))
        return Document(URL, b"<p>Open now</p>")

    ready.side_effect = remove_watch
    assert asyncio.run(runner.run_once(isolated))
    with Session(isolated) as db:
        assert db.scalars(select(EventRecord.watch_id)).one() == watches[2]
        assert count(db, NotificationOutbox) == 1


def test_failed_check_records_error_and_schedules_retry(isolated, watches, ready):
    ready.side_effect = FetchError("timeout")
    assert asyncio.run(runner.run_once(isolated))
    with Session(isolated) as db:
        job = db.get(Job, watches[0])
        assert job.status == "pending" and job.retry_until == job.next_run_at
        assert job.last_error == "timeout"
        assert (
            db.scalar(
                select(ObservationRecord.error_reason).where(
                    ObservationRecord.status == "error"
                )
            )
            == "fetch"
        )
        assert count(db, EventRecord) == count(db, NotificationOutbox) == 0


def test_cli_once_preserves_history_without_channels(isolated, ready, monkeypatch):
    from app import database
    from app.worker.__main__ import main

    with Session(isolated) as db, db.begin():
        db.execute(delete(NotificationChannel))
    monkeypatch.setattr(database, "engine", isolated)
    monkeypatch.setattr("sys.argv", ["app.worker", "--once"])
    main()
    ready.assert_awaited_once()
    with Session(isolated) as db:
        assert count(db, EventRecord) == 2
        assert count(db, NotificationOutbox) == 0


def test_revoke_source_during_fetch(isolated, watches, ready):
    def revoke(*args, **kwargs):
        with Session(isolated) as db, db.begin():
            db.get(Source, watches[0]).enabled = False
        return Document(URL, b"<p>Open now</p>")

    ready.side_effect = revoke
    assert asyncio.run(runner.run_once(isolated))
    with Session(isolated) as db:
        assert count(db, ObservationRecord) == 1
        assert count(db, EventRecord) == count(db, NotificationOutbox) == 0


def test_late_fetch_cannot_replace_newer_watch_state(isolated, watches, ready):
    def newer_result(*args, **kwargs):
        with Session(isolated) as db, db.begin():
            check = Observation(
                source_id=watches[0],
                source_url=URL,
                fetched_at=db.scalar(select(func.clock_timestamp())),
                items=(Item(text="Still closed", link=URL),),
            )
            for watch_id in watches[1:]:
                process_check(db, watch_id, check)
        return Document(URL, b"<p>Open now</p>")

    ready.side_effect = newer_result
    assert asyncio.run(runner.run_once(isolated))
    with Session(isolated) as db:
        assert count(db, ObservationRecord) == 2
        for state in db.scalars(select(WatchState)):
            assert state.baseline["items"][0]["item"]["text"] == "Still closed"
        assert count(db, EventRecord) == count(db, NotificationOutbox) == 0


def test_competing_poll_cannot_fetch_running_job(isolated, ready):
    async def check_competitor(*args, **kwargs):
        assert not await runner.run_once(isolated)
        return Document(URL, b"<p>Open now</p>")

    ready.side_effect = check_competitor
    assert asyncio.run(runner.run_once(isolated))
    ready.assert_awaited_once()
    with Session(isolated) as db:
        assert count(db, EventRecord) == 2
        assert count(db, NotificationOutbox) == 3


def test_loop_polls_again_after_idle_or_database_error(monkeypatch):
    poll = AsyncMock(
        side_effect=[RuntimeError("offline"), False, True, asyncio.CancelledError()]
    )
    sleep = AsyncMock()
    monkeypatch.setattr(runner, "run_once", poll)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runner.run_forever(None))
    assert sleep.await_count == 2
