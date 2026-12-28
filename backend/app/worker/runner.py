"""Run one source at a time per worker process."""

import asyncio
import logging

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.models import Source, Watch, WatchSource
from app.persistence import process_check
from app.worker.checks import (
    ADAPTERS,
    Batch,
    ClaimResult,
    Result,
    claim_batch,
    fetch_batch,
    finish_batch,
)
from app.worker.scheduler import LeaseLost

logger = logging.getLogger(__name__)
POLL_SECONDS = 2


def apply_result(db: Session, batch: Batch, result: Result) -> None:
    """Lock watches before the job, matching the API's edit and delete order."""
    source_id = batch.lease.source_id
    watch_ids = db.scalars(
        select(Watch.id)
        .join(WatchSource)
        .where(
            WatchSource.source_id == source_id,
            Watch.id.in_(batch.watch_ids),
            Watch.status == "active",
        )
        .order_by(Watch.id)
        .with_for_update(of=Watch)
    ).all()
    source = db.get(Source, source_id, with_for_update={"read": True})
    if (
        source is None
        or not source.permitted
        or source.custom != batch.custom
        or source.canonical_url != str(batch.context.source_url)
        or ADAPTERS.get(source.adapter) is not type(batch.adapter)
    ):
        raise LeaseLost("Source changed during the check")
    for watch_id in watch_ids:
        process_check(db, watch_id, result.check)
    # A stale claim aborts every write, including pending notifications.
    finish_batch(db, batch, result)


async def run_once(engine: Engine) -> bool:
    """Commit reservations before HTTP and use a fresh transaction for results."""
    # Release locks between deferrals. Bound work in a serverless invocation.
    for _ in range(10):
        with Session(engine) as db, db.begin():
            batch = claim_batch(db)
        if batch is None:
            return False
        if batch is not ClaimResult.SKIPPED:
            break
    else:
        return False
    result = await fetch_batch(batch)
    try:
        with Session(engine) as db, db.begin():
            apply_result(db, batch, result)
    except LeaseLost:
        logger.info("Discarded obsolete check for source %s", batch.lease.source_id)
    return True


async def run_forever(engine: Engine) -> None:
    while True:
        try:
            if await run_once(engine):
                continue
        except Exception as exc:
            # Database errors may contain private parameters. Leave recovery to the lease.
            logger.error("Worker iteration failed (%s)", type(exc).__name__)
        await asyncio.sleep(POLL_SECONDS)
