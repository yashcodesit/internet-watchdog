import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.fetcher import Document, FetchError
from app.models import HostLimit, Job, ObservationRecord, Source, Watch, WatchSource
from app.persistence import process_check
from app.worker import checks, runner
from app.worker.scheduler import sync_schedule


@pytest.fixture
def batch(isolated, watches):
    with Session(isolated) as db, db.begin():
        sync_schedule(db, watches[0])
        return checks.claim_batch(db)


def run(monkeypatch, batch, failure=None):
    url = str(batch.context.source_url)
    request = AsyncMock(
        return_value=Document(url, b"<p>Closed</p>"), side_effect=failure
    )
    monkeypatch.setattr(checks, "fetch", request)
    result = asyncio.run(checks.fetch_batch(batch))
    request.assert_awaited_once_with(
        url, allowed_urls=frozenset({url}), follow_redirects=False
    )
    return result


def test_one_observation_and_independent_cadences(
    isolated, watches, batch, monkeypatch
):
    source, fast, slow = watches
    assert set(batch.watch_ids) == {fast, slow}
    result = run(monkeypatch, batch)
    with Session(isolated) as db, db.begin():
        for watch in batch.watch_ids:
            process_check(db, watch, result.check)
        checks.finish_batch(db, batch, result)
        db.get(Watch, slow).interval_seconds = 600
        record = db.scalars(select(ObservationRecord)).one()
        record.fetched_at -= timedelta(seconds=90)
        job = db.get(Job, source)
        job.last_started_at = job.next_run_at = record.fetched_at
        db.get(HostLimit, batch.hostname).next_allowed_at = record.fetched_at
    with Session(isolated) as db, db.begin():
        assert checks.claim_batch(db).watch_ids == (fast,)


def add_source(db, host, watch):
    source = Source(
        canonical_url=f"https://{host}/other",
        adapter="rss",
        enabled=True,
        access_policy={"reviewed": True},
        minimum_interval_seconds=60,
    )
    db.add(source)
    db.flush()
    db.add(WatchSource(source_id=source.id, watch_id=watch))
    sync_schedule(db, source.id)
    return source.id


def test_retry_after_survives_edits_and_blocks_only_same_host(
    isolated, batch, monkeypatch
):
    result = run(monkeypatch, batch, FetchError("http", 429, "600"))
    with Session(isolated) as db, db.begin():
        now = db.scalar(select(func.clock_timestamp()))
        checks.finish_batch(db, batch, result)
        sync_schedule(db, batch.lease.source_id)
        other = add_source(db, batch.hostname, batch.watch_ids[0])
    with Session(isolated) as db, db.begin():
        job = db.get(Job, batch.lease.source_id)
        assert job.retry_until == job.next_run_at >= now + timedelta(seconds=600)
        assert job.last_error == "http_429" and job.attempts == 1
        assert checks.claim_batch(db) is checks.ClaimResult.SKIPPED
        deferred = db.get(Job, other)
        assert deferred.attempts == 0 and deferred.last_started_at is None
        assert deferred.next_run_at == job.retry_until
        different = add_source(db, "other.example", batch.watch_ids[0])
    with Session(isolated) as db, db.begin():
        assert checks.claim_batch(db).lease.source_id == different


def test_same_poll_reaches_other_hosts_during_cooldown(isolated, batch, monkeypatch):
    with Session(isolated) as db, db.begin():
        db.get(HostLimit, batch.hostname).next_allowed_at = datetime.now(
            UTC
        ) + timedelta(minutes=3)
        waiting = add_source(db, batch.hostname, batch.watch_ids[0])
        ready = add_source(db, "other.example", batch.watch_ids[0])
        db.get(Source, ready).adapter = "html"
    url = "https://other.example/other"
    request = AsyncMock(return_value=Document(url, b"<p>Closed</p>"))
    monkeypatch.setattr(checks, "fetch", request)
    assert asyncio.run(runner.run_once(isolated))
    request.assert_awaited_once_with(
        url, allowed_urls=frozenset({url}), follow_redirects=False
    )
    with Session(isolated) as db:
        assert db.get(Job, waiting).last_started_at is None
        assert (
            db.get(Job, waiting).next_run_at
            == db.get(HostLimit, batch.hostname).next_allowed_at
        )
        assert db.scalars(select(ObservationRecord.source_id)).one() == ready


@pytest.mark.parametrize(
    "error,attempt", [(FetchError("http", 403), 1), (FetchError("timeout"), 5)]
)
def test_stops_after_denial_or_exhaustion(isolated, batch, monkeypatch, error, attempt):
    result = run(monkeypatch, batch, error)
    with Session(isolated) as db, db.begin():
        job = db.get(Job, batch.lease.source_id)
        job.attempts = attempt
        checks.finish_batch(db, batch, result)
        sync_schedule(db, job.source_id)
        assert job.status == "failed" and job.lease_token is None
        assert job.retry_until is None


def test_backoff_and_success_reset(isolated, batch, monkeypatch):
    result = run(monkeypatch, batch, FetchError("network"))
    with Session(isolated) as db, db.begin():
        job = db.get(Job, batch.lease.source_id)
        job.attempts = 3
        before = db.scalar(select(func.clock_timestamp()))
        checks.finish_batch(db, batch, result)
        after = db.scalar(select(func.clock_timestamp()))
        assert (
            before + timedelta(seconds=120)
            <= job.retry_until
            <= after + timedelta(seconds=150)
        )
        past = before - timedelta(minutes=5)
        job.retry_until = job.next_run_at = job.last_started_at = past
        db.get(HostLimit, batch.hostname).next_allowed_at = past
    with Session(isolated) as db, db.begin():
        retry = checks.claim_batch(db)
        assert retry.lease.attempt == 4
    success = run(monkeypatch, retry)
    with Session(isolated) as db, db.begin():
        checks.finish_batch(db, retry, success)
        job = db.get(Job, retry.lease.source_id)
        assert job.attempts == 0 and job.retry_until is None and job.last_error is None


def test_pause_does_not_clear_retry_budget(isolated, batch, monkeypatch):
    result = run(monkeypatch, batch, FetchError("timeout"))
    with Session(isolated) as db, db.begin():
        checks.finish_batch(db, batch, result)
        job = db.get(Job, batch.lease.source_id)
        deadline = job.retry_until
        for watch in batch.watch_ids:
            db.get(Watch, watch).status = "paused"
        sync_schedule(db, job.source_id)
        assert job.status == "paused"
        db.get(Watch, batch.watch_ids[0]).status = "active"
        sync_schedule(db, job.source_id)
        assert job.attempts == 1 and job.next_run_at == deadline


def test_retry_dates_and_invalid_headers():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert checks.retry_deadline(
        "Thu, 01 Jan 2026 00:01:00 GMT", now
    ) == now + timedelta(minutes=1)
    for invalid in ("-1", "junk", "9" * 1000, None):
        assert checks.retry_deadline(invalid, now) is None
