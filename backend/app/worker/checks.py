"""Reserve a public request, fetch outside the transaction, then reschedule."""

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from enum import Enum
from uuid import UUID

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.adapters.base import SourceAdapter, observe
from app.adapters.html import HtmlAdapter, PublicPageAdapter
from app.adapters.notices import BOARDS, NoticeAdapter
from app.adapters.rss import RssAdapter
from app.fetcher import FetchError, fetch, validate_url
from app.models import (
    HostLimit,
    Job,
    ObservationRecord,
    Source,
    Watch,
    WatchSource,
    WatchState,
)
from app.schemas.observation import CheckContext, CheckResult, FailedCheck
from app.websites import check_robots
from app.worker.scheduler import Lease, claim_due, complete, host_key, leased_job

HOST_GAP = timedelta(seconds=2)
MAX_ATTEMPTS = 5
ADAPTERS = {"html": HtmlAdapter, "rss": RssAdapter, "official_notice": NoticeAdapter}


@dataclass(frozen=True)
class Batch:
    lease: Lease
    hostname: str
    context: CheckContext
    adapter: SourceAdapter
    watch_ids: tuple[UUID, ...]
    custom: bool = False


@dataclass(frozen=True)
class Result:
    check: CheckResult
    error: str | None = None
    transient: bool = False
    retry_after: str | None = None


def _due_watches(db: Session, job: Job) -> tuple[UUID, ...]:
    query = (
        select(Watch.id)
        .join(WatchSource)
        .outerjoin(WatchState)
        .outerjoin(ObservationRecord)
        .where(
            WatchSource.source_id == job.source_id,
            Watch.status == "active",
            or_(
                ObservationRecord.id.is_(None),
                ObservationRecord.status == "error",
                func.extract(
                    "epoch", job.last_started_at - ObservationRecord.fetched_at
                )
                >= Watch.interval_seconds,
            ),
        )
        .order_by(Watch.id)
    )
    return tuple(db.scalars(query))


def _release(job: Job, deadline: datetime | None) -> None:
    job.lease_token = job.lease_until = None
    job.status = "failed" if deadline is None else "pending"
    if deadline is not None:
        job.next_run_at = deadline


class ClaimResult(Enum):
    SKIPPED = "skipped"


def claim_batch(db: Session) -> Batch | ClaimResult | None:
    """Only None means the queue has no due work. Commit each skipped job."""
    lease = claim_due(db)
    if lease is None:
        return None
    job = leased_job(db, lease)
    source = db.get(Source, lease.source_id, populate_existing=True)
    try:
        url = httpx.URL(source.canonical_url)
        validate_url(url)
        context = CheckContext(
            source_id=source.id,
            source_url=source.canonical_url,
            fetched_at=job.last_started_at,
        )
        if (
            str(url) != source.canonical_url
            or str(context.source_url) != source.canonical_url
            or source.adapter not in ADAPTERS
            or (
                source.adapter == "official_notice"
                and source.canonical_url not in BOARDS
            )
            or not source.permitted
        ):
            raise ValueError
    except (ValueError, httpx.InvalidURL, FetchError):
        job.last_error = "blocked"
        _release(job, None)
        return ClaimResult.SKIPPED

    ids = _due_watches(db, job)
    if not ids:
        complete(db, lease)
        return ClaimResult.SKIPPED

    hostname = host_key(url)
    db.execute(
        insert(HostLimit)
        .values(hostname=hostname, next_allowed_at=func.clock_timestamp())
        .on_conflict_do_nothing(index_elements=[HostLimit.hostname])
    )
    limit = db.get(HostLimit, hostname, with_for_update=True, populate_existing=True)
    now = db.scalar(select(func.clock_timestamp()))
    if limit.next_allowed_at > now:
        job.last_started_at = lease.previous_start
        job.attempts -= 1
        _release(job, limit.next_allowed_at)
        return ClaimResult.SKIPPED
    # Reserve time for the robots request, the gap and the page request.
    limit.next_allowed_at = now + (timedelta(seconds=35) if source.custom else HOST_GAP)
    return Batch(
        lease, hostname, context, ADAPTERS[source.adapter](), ids, source.custom
    )


async def fetch_batch(batch: Batch) -> Result:
    return await fetch_result(batch.context, batch.adapter, batch.custom)


async def fetch_result(
    context: CheckContext, adapter: SourceAdapter, custom: bool
) -> Result:
    """Custom pages also require a same-host robots check. Never follow redirects."""
    url = str(context.source_url)
    try:
        if custom:
            await check_robots(url)
        document = await fetch(
            url, allowed_urls=frozenset({url}), follow_redirects=False
        )
    except FetchError as exc:
        blocked = exc.code == "blocked" or exc.status in (401, 403)
        check = FailedCheck(
            **context.model_dump(), reason="blocked" if blocked else "fetch"
        )
        transient = exc.code in ("network", "timeout", "empty") or exc.status in (
            408,
            429,
            500,
            502,
            503,
            504,
        )
        code = f"http_{exc.status}" if exc.code == "http" else exc.code
        return Result(check, code, transient, exc.retry_after)
    check = observe(PublicPageAdapter() if custom else adapter, context, document.body)
    if isinstance(check, FailedCheck):
        return Result(check, check.reason, transient=True)
    return Result(check)


def retry_deadline(value: str | None, now: datetime) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    try:
        if value.isascii() and value.isdecimal():
            return now + timedelta(seconds=int(value))
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return date.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def finish_batch(db: Session, batch: Batch, result: Result) -> None:
    """Call in the same transaction as the per-watch result writes."""
    if result.error is None:
        complete(db, batch.lease)
        return
    job = leased_job(db, batch.lease)
    job.last_error = result.error
    now = db.scalar(select(func.clock_timestamp()))
    delay = 30 * 2 ** min(job.attempts - 1, MAX_ATTEMPTS - 1)
    backoff = now + timedelta(seconds=delay * random.uniform(1, 1.25))
    server = retry_deadline(result.retry_after, now)
    if result.error == "http_429" or (result.error == "http_503" and server):
        db.execute(
            update(HostLimit)
            .where(HostLimit.hostname == batch.hostname)
            .values(
                next_allowed_at=func.greatest(
                    HostLimit.next_allowed_at, max(backoff, server or now)
                )
            )
        )
    job.retry_until = None
    if result.transient and job.attempts < MAX_ATTEMPTS:
        minimum = db.get(Source, job.source_id).minimum_interval_seconds
        job.retry_until = max(
            backoff, server or now, job.last_started_at + timedelta(seconds=minimum)
        )
    _release(job, job.retry_until)
