from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from alembic import command
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Job, Source, Watch
from app.worker.scheduler import LeaseLost, claim_due, complete, sync_schedule


@pytest.fixture
def scheduled(isolated, watches):
    source_id, first, second = watches
    with Session(isolated) as db, db.begin():
        sync_schedule(db, source_id)
    return source_id, first, second


def claim(engine):
    with Session(engine) as db, db.begin():
        return claim_due(db)


def test_only_one_worker_claims_due_job(isolated, scheduled):
    barrier = Barrier(2)

    def worker():
        barrier.wait(timeout=10)
        return claim(isolated)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(worker) for _ in range(2)]
    (lease,) = [value for future in results if (value := future.result()) is not None]
    assert lease.source_id == scheduled[0] and lease.attempt == 1
    assert claim(isolated) is None
    with Session(isolated) as db, db.begin():
        complete(db, lease)
    with Session(isolated) as db:
        job = db.get(Job, lease.source_id)
        assert job.status == "pending" and job.attempts == 0
        assert job.next_run_at == job.last_started_at + timedelta(seconds=60)
        assert job.lease_token is job.lease_until is None
    assert claim(isolated) is None


def test_skip_locked_and_rollback(isolated, scheduled):
    with Session(isolated) as holder:
        assert claim_due(holder)
        with Session(isolated) as other:
            other.execute(text("SET LOCAL lock_timeout = '1s'"))
            assert claim_due(other) is None
        holder.rollback()
    assert claim(isolated).attempt == 1


def test_future_job_waits_until_due(isolated, scheduled):
    with Session(isolated) as db, db.begin():
        job = db.get(Job, scheduled[0])
        job.next_run_at += timedelta(hours=1)
    assert claim(isolated) is None
    with Session(isolated) as db, db.begin():
        db.get(Job, scheduled[0]).next_run_at -= timedelta(hours=2)
    assert claim(isolated).source_id == scheduled[0]


def test_recover_expired_lease_and_fence_old_worker(isolated, scheduled):
    original = claim(isolated)
    with Session(isolated) as db, db.begin():
        job = db.get(Job, original.source_id)
        job.lease_until = db.scalar(select(func.clock_timestamp())) - timedelta(
            seconds=1
        )
    with pytest.raises(LeaseLost), Session(isolated) as db, db.begin():
        complete(db, original)
    # An expired lease cannot override a public source's minimum interval.
    assert claim(isolated) is None
    with Session(isolated) as db, db.begin():
        db.get(Job, original.source_id).last_started_at -= timedelta(minutes=2)
    replacement = claim(isolated)
    assert replacement.token != original.token and replacement.attempt == 2
    with pytest.raises(LeaseLost), Session(isolated) as db, db.begin():
        complete(db, original)
    with Session(isolated) as db, db.begin():
        complete(db, replacement)
    with pytest.raises(LeaseLost), Session(isolated) as db, db.begin():
        complete(db, replacement)


def test_schedule_tracks_active_intervals_and_minimum(isolated, scheduled):
    source_id, first, second = scheduled
    lease = claim(isolated)
    with Session(isolated) as db, db.begin():
        db.get(Watch, first).interval_seconds = 120
        db.get(Watch, second).interval_seconds = 300
        sync_schedule(db, source_id)
        complete(db, lease)
    with Session(isolated) as db, db.begin():
        job = db.get(Job, source_id)
        assert job.next_run_at == job.last_started_at + timedelta(seconds=120)
        db.get(Watch, first).status = "paused"
        sync_schedule(db, source_id)
        assert job.next_run_at == job.last_started_at + timedelta(seconds=300)
        db.get(Source, source_id).minimum_interval_seconds = 600
        sync_schedule(db, source_id)
        assert job.next_run_at == job.last_started_at + timedelta(seconds=600)


def test_last_pause_invalidates_lease(isolated, scheduled):
    source_id, first, second = scheduled
    lease = claim(isolated)
    with Session(isolated) as db, db.begin():
        for watch_id in (first, second):
            db.get(Watch, watch_id).status = "paused"
        sync_schedule(db, source_id)
    with pytest.raises(LeaseLost), Session(isolated) as db, db.begin():
        complete(db, lease)
    assert claim(isolated) is None


@pytest.mark.parametrize("field,value", [("enabled", False), ("access_policy", {})])
def test_source_revocation_blocks_claim(isolated, scheduled, field, value):
    with Session(isolated) as db, db.begin():
        setattr(db.get(Source, scheduled[0]), field, value)
    assert claim(isolated) is None


def test_migration_schedules_existing_active_sources(migrated):
    conn, config, _ = migrated
    command.downgrade(config, "0001")
    conn.execute(
        text("""
        INSERT INTO users(email,password_hash) VALUES ('test@example.org','test')
    """)
    )
    conn.execute(
        text("""
        INSERT INTO watches(user_id,condition_json,interval_seconds)
        SELECT id, jsonb_build_object('kind','text_changed'), 300 FROM users
    """)
    )
    conn.execute(
        text("""
        INSERT INTO sources(canonical_url,adapter,access_policy,minimum_interval_seconds,enabled)
        VALUES ('https://campus.example/', 'html', jsonb_build_object('reviewed',true), 60, true)
    """)
    )
    conn.execute(
        text(
            "INSERT INTO watch_sources(watch_id,source_id) SELECT w.id,s.id FROM watches w CROSS JOIN sources s"
        )
    )
    command.upgrade(config, "head")
    assert conn.scalar(select(Job.status)) == "pending"
