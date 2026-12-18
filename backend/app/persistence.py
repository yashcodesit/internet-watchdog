"""Persist one trusted source result within the caller's database transaction."""

from uuid import UUID, uuid5

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.changes import page_report
from app.evaluator.conditions import AlertPolicy, Condition
from app.evaluator.matching import Outcome
from app.models import (
    EventRecord,
    NotificationChannel,
    NotificationOutbox,
    ObservationRecord,
    Source,
    Watch,
    WatchSource,
    WatchState,
)
from app.monitor import Decision, Monitor, Snapshot
from app.prices import direct_offer, record_price
from app.schemas.observation import CheckResult, FailedCheck, Observation

_condition = TypeAdapter(Condition)


def _record_observation(db: Session, check: CheckResult) -> UUID:
    # Watches consuming one public fetch share its source ID and UTC timestamp.
    record_id = uuid5(check.source_id, check.fetched_at.isoformat())
    facts = check.model_dump(mode="json") if isinstance(check, Observation) else None
    reason = check.reason if isinstance(check, FailedCheck) else None
    statement = (
        insert(ObservationRecord)
        .values(
            id=record_id,
            source_id=check.source_id,
            fetched_at=check.fetched_at,
            status=check.status,
            normalized_data=facts,
            content_hash=check.content_hash if isinstance(check, Observation) else None,
            error_reason=reason,
        )
        .on_conflict_do_nothing(index_elements=[ObservationRecord.id])
        .returning(ObservationRecord.id)
    )
    if db.scalar(statement) is None:
        existing = db.get(ObservationRecord, record_id)
        if existing.normalized_data != facts or existing.error_reason != reason:
            raise ValueError("Conflicting results for one source check")
    return record_id


def process_check(db: Session, watch_id: UUID, check: CheckResult) -> Decision:
    """Apply an already fetched result. Call inside Session.begin(), after network I/O."""
    # Serialize with watch edits and other checks, including the first baseline.
    watch = db.scalar(
        select(Watch)
        .join(WatchSource)
        .where(Watch.id == watch_id, WatchSource.source_id == check.source_id)
        .with_for_update(of=Watch)
        .execution_options(populate_existing=True)
    )
    if watch is None:
        raise ValueError("Watch and source are not linked")
    if watch.status != "active":
        return Decision(skipped="paused")
    source = db.get(
        Source, check.source_id, with_for_update={"read": True}, populate_existing=True
    )
    if not source.permitted:
        return Decision(skipped="blocked")

    state = db.get(WatchState, (watch_id, check.source_id), populate_existing=True)
    if state is None:
        state = WatchState(watch_id=watch_id, source_id=check.source_id, check_count=0)
    last_check = None
    if state.last_processed_observation_id:
        last_check = db.scalar(
            select(ObservationRecord.fetched_at).where(
                ObservationRecord.id == state.last_processed_observation_id
            )
        )
    policy = AlertPolicy.model_validate(watch.alert_policy)
    monitor = Monitor(
        watch.id,
        check.source_id,
        _condition.validate_python(watch.condition_json),
        snapshot=Snapshot.model_validate(state.baseline)
        if state.baseline is not None
        else None,
        last_check=last_check,
        **policy.model_dump(),
    )
    prior = monitor.snapshot().items
    decision = monitor.process(check)
    if decision.skipped == "stale":
        return decision

    state.last_processed_observation_id = _record_observation(db, check)
    state.check_count += 1
    if source.custom and monitor.rule.kind == "text_changed":
        state.latest_report = page_report(
            prior[0] if prior else None,
            check.items[0] if isinstance(check, Observation) else None,
            decision.outcomes[0] if decision.outcomes else None,
            monitor.rule.include_product,
        )
    if isinstance(check, Observation):
        if (
            watch.condition_json["kind"] in {"numeric_threshold", "stock"}
            and len(check.items) == 1
        ):
            item = check.items[0]
            if item.currency and item.value is not None and item.value > 0:
                record_price(
                    db,
                    watch.user_id,
                    item.currency,
                    direct_offer(source.canonical_url, item),
                    check.fetched_at,
                )
        state.baseline = monitor.snapshot().model_dump(mode="json")
        if Outcome.MATCH in decision.outcomes:
            state.last_match = True
        elif all(outcome is Outcome.NO_MATCH for outcome in decision.outcomes):
            state.last_match = False
    db.add(state)
    for event in decision.events:
        db.add(
            EventRecord(
                user_id=watch.user_id,
                watch_id=watch_id,
                source_id=check.source_id,
                dedupe_key=event.dedupe_key,
                evidence=event.model_dump(mode="json"),
            )
        )
    db.flush()
    if decision.events:
        deliveries = (
            select(EventRecord.user_id, EventRecord.id, NotificationChannel.id)
            .join(
                NotificationChannel, NotificationChannel.user_id == EventRecord.user_id
            )
            .where(
                EventRecord.watch_id == watch.id,
                EventRecord.dedupe_key.in_(
                    [event.dedupe_key for event in decision.events]
                ),
                NotificationChannel.enabled,
                NotificationChannel.verified_at.is_not(None),
            )
            .with_for_update(read=True, of=NotificationChannel)
        )
        db.execute(
            insert(NotificationOutbox)
            .from_select(["user_id", "event_id", "channel_id"], deliveries)
            .on_conflict_do_nothing(index_elements=["event_id", "channel_id"])
        )
    return decision
