"""Schedule public sources and claim work in short PostgreSQL transactions."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import HostLimit, Job, ObservationRecord, Source, Watch, WatchSource

LEASE_TIME = timedelta(seconds=60)


@dataclass(frozen=True)
class Lease:
    source_id: UUID
    token: UUID
    expires_at: datetime
    attempt: int
    previous_start: datetime | None


class LeaseLost(Exception):
    """The caller must roll back any result writes from this attempt."""


def _active(source_id):
    return (
        select(Watch.interval_seconds)
        .join(WatchSource)
        .where(WatchSource.source_id == source_id, Watch.status == "active")
    )


def _interval(db: Session, source_id: UUID) -> timedelta | None:
    shortest = db.scalar(_active(source_id).order_by(Watch.interval_seconds).limit(1))
    if shortest is None:
        return None
    minimum = db.scalar(
        select(Source.minimum_interval_seconds).where(Source.id == source_id)
    )
    return timedelta(seconds=max(shortest, minimum))


def host_key(url: httpx.URL) -> str:
    return url.raw_host.decode("ascii").rstrip(".").lower()


def estimate_check(
    db: Session, watch: Watch, source: Source, last: ObservationRecord | None
) -> tuple[str, datetime | None]:
    """Project the first source run eligible for this individual watch."""
    job = db.get(Job, source.id)
    if not job or job.status == "paused":
        return "unscheduled", None
    if job.status == "failed":
        return "failed", None

    now = db.scalar(select(func.clock_timestamp()))
    eligible = watch.created_at
    if last and last.status == "ok":
        eligible = last.fetched_at + timedelta(seconds=watch.interval_seconds)
    running = job.status == "running" and job.lease_until > now
    if running:
        if eligible <= job.last_started_at:
            return "checking", None
        candidate = job.last_started_at
    else:
        candidate = job.next_run_at
        if job.last_started_at:
            minimum = job.last_started_at + timedelta(
                seconds=source.minimum_interval_seconds
            )
            candidate = max(candidate, minimum)
        limit = db.get(HostLimit, host_key(httpx.URL(source.canonical_url)))
        if limit:
            candidate = max(candidate, limit.next_allowed_at)
    anchor = candidate if running else max(candidate, now)
    if eligible > anchor:
        cadence = _interval(db, source.id)
        if cadence is None:
            return "unscheduled", None
        # A slower watch can skip several shared polls. Round up to the next one.
        steps, remainder = divmod(eligible - anchor, cadence)
        candidate = anchor + cadence * (steps + bool(remainder))
    return ("retrying" if job.retry_until else "scheduled"), candidate


def _release(job: Job, status: str) -> None:
    job.status = status
    job.lease_token = None
    job.lease_until = None
    if job.retry_until is None:
        job.attempts = 0


def sync_schedule(db: Session, source_id: UUID) -> None:
    """Recompute the source schedule in the transaction changing a subscription."""
    db.flush()
    db.execute(
        insert(Job)
        .values(source_id=source_id, next_run_at=func.clock_timestamp())
        .on_conflict_do_nothing(index_elements=[Job.source_id])
    )
    job = db.get(Job, source_id, with_for_update=True, populate_existing=True)
    if job.status == "failed":
        return
    interval = _interval(db, source_id)
    if interval is None:
        _release(job, "paused")
    elif job.status != "running":
        job.status = "pending"
        if job.retry_until:
            job.next_run_at = job.retry_until
        elif job.last_started_at:
            job.next_run_at = job.last_started_at + interval


def claim_due(db: Session) -> Lease | None:
    """Claim one job. Commit this transaction before fetching anything."""
    now = func.statement_timestamp()
    due = or_(
        and_(Job.status == "pending", Job.next_run_at <= now),
        and_(Job.status == "running", Job.lease_until <= now),
    )
    job = db.scalar(
        select(Job)
        .join(Source)
        .where(
            due,
            Source.enabled,
            or_(
                Source.access_policy.contains({"reviewed": True}),
                Source.access_policy.contains(
                    {"custom_website": True, "authorized": True}
                ),
            ),
            _active(Job.source_id).exists(),
            or_(
                Job.last_started_at.is_(None),
                func.extract("epoch", now - Job.last_started_at)
                >= Source.minimum_interval_seconds,
            ),
        )
        .order_by(Job.next_run_at, Job.source_id)
        .limit(1)
        .with_for_update(of=Job, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if job is None:
        return None
    previous_start = job.last_started_at
    job.last_started_at = db.scalar(select(func.clock_timestamp()))
    job.status = "running"
    job.lease_until = job.last_started_at + LEASE_TIME
    job.lease_token = uuid4()
    job.attempts += 1
    db.flush()
    return Lease(
        job.source_id, job.lease_token, job.lease_until, job.attempts, previous_start
    )


def leased_job(db: Session, lease: Lease) -> Job:
    job = db.get(Job, lease.source_id, with_for_update=True, populate_existing=True)
    now = db.scalar(select(func.clock_timestamp()))
    if job is None or job.lease_token != lease.token or job.lease_until <= now:
        raise LeaseLost("Job lease expired or was replaced")
    return job


def complete(db: Session, lease: Lease) -> None:
    """Finish in the result transaction. A stale lease must abort that transaction."""
    job = leased_job(db, lease)
    job.retry_until = None
    job.last_error = None
    interval = _interval(db, lease.source_id)
    if interval is None:
        _release(job, "paused")
    else:
        job.next_run_at = job.last_started_at + interval
        _release(job, "pending")
