"""Authenticated management of single-source watches."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import load_only

from app.auth import CurrentUser, owned_watch
from app.database import Database
from app.evaluator.conditions import AlertPolicy, Condition
from app.fetcher import FetchError, validate_url
from app.models import (
    EventRecord,
    ObservationRecord,
    Source,
    Watch,
    WatchSource,
    WatchState,
)
from app.monitor import Event
from app.worker.scheduler import estimate_check, sync_schedule

router = APIRouter(tags=["watches"])
OwnedWatch = Annotated[Watch, Depends(owned_watch)]
Interval = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
Status = Literal["active", "paused"]

# The current generic parsers only extract text. Structured adapters can
# declare additional capabilities here when they are implemented.
_KINDS = {
    "html": ("keyword_appears", "text_changed"),
    "rss": ("keyword_appears", "text_changed"),
}


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WatchDraft(Payload):
    source_id: UUID
    condition: Condition
    interval_seconds: Interval
    alert_policy: AlertPolicy = Field(default_factory=AlertPolicy)


class WatchPatch(Payload):
    condition: Condition | None = None
    interval_seconds: Interval | None = None
    alert_policy: AlertPolicy | None = None
    status: Status | None = None

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("Provide at least one edit and omit unchanged fields")
        return self


class SourceInfo(BaseModel):
    id: UUID
    canonical_url: str
    adapter: str
    minimum_interval_seconds: int
    condition_kinds: tuple[str, ...]


class Preview(WatchDraft):
    source: SourceInfo


class WatchInfo(WatchDraft):
    id: UUID
    created_at: datetime
    status: Status


class WatchDetails(BaseModel):
    watch: WatchInfo
    source: SourceInfo | None
    state: str
    last_check_at: datetime | None
    check_count: int
    last_error: str | None
    next_check_at: datetime | None


class EventInfo(BaseModel):
    id: UUID
    created_at: datetime
    evidence: Event


def _public_source(source: Source) -> SourceInfo | None:
    if not source.enabled or source.adapter not in _KINDS:
        return None
    policy = source.access_policy
    if (
        not isinstance(policy, dict)
        or policy.get("reviewed") is not True
        or policy.get("private")
    ):
        return None
    try:
        url = httpx.URL(source.canonical_url)
        if str(url) != source.canonical_url:
            return None
        validate_url(url)
    except (httpx.InvalidURL, FetchError, ValueError):
        return None
    return SourceInfo(
        id=source.id,
        canonical_url=source.canonical_url,
        adapter=source.adapter,
        minimum_interval_seconds=source.minimum_interval_seconds,
        condition_kinds=_KINDS[source.adapter],
    )


def _validate(db: Database, draft: WatchDraft) -> SourceInfo:
    source = db.get(Source, draft.source_id, with_for_update={"read": True})
    info = _public_source(source) if source else None
    if info is None:
        raise HTTPException(404, "Source unavailable")
    if draft.interval_seconds < info.minimum_interval_seconds:
        raise HTTPException(
            422, f"Minimum interval is {info.minimum_interval_seconds} seconds"
        )
    if draft.condition.kind not in info.condition_kinds:
        raise HTTPException(422, "Source does not support this condition")
    return info


def _info(watch: Watch, source_id: UUID) -> WatchInfo:
    return WatchInfo(
        id=watch.id,
        source_id=source_id,
        condition=watch.condition_json,
        interval_seconds=watch.interval_seconds,
        alert_policy=watch.alert_policy,
        status=watch.status,
        created_at=watch.created_at,
    )


def _source_id(db: Database, watch: Watch) -> UUID:
    return db.scalars(
        select(WatchSource.source_id).where(WatchSource.watch_id == watch.id)
    ).one()


@router.get("/sources")
def sources(user: CurrentUser, db: Database) -> list[SourceInfo]:
    rows = db.scalars(
        select(Source).where(Source.enabled).order_by(Source.canonical_url)
    )
    return [info for row in rows if (info := _public_source(row)) is not None]


@router.post("/watches/preview")
def preview(draft: WatchDraft, user: CurrentUser, db: Database) -> Preview:
    """Validate configuration without a network request or a database write."""
    return Preview(**draft.model_dump(), source=_validate(db, draft))


@router.post("/watches", status_code=201)
def create_watch(draft: WatchDraft, user: CurrentUser, db: Database) -> WatchInfo:
    _validate(db, draft)
    watch = Watch(
        user_id=user.id,
        interval_seconds=draft.interval_seconds,
        condition_json=draft.condition.model_dump(mode="json"),
        alert_policy=draft.alert_policy.model_dump(),
    )
    db.add(watch)
    db.flush()
    db.add(WatchSource(watch_id=watch.id, source_id=draft.source_id))
    sync_schedule(db, draft.source_id)
    result = _info(watch, draft.source_id)
    db.commit()
    return result


@router.get("/watches")
def list_watches(user: CurrentUser, db: Database) -> list[WatchInfo]:
    query = (
        select(Watch, WatchSource.source_id)
        .join(WatchSource)
        .where(Watch.user_id == user.id)
        .order_by(Watch.created_at.desc(), Watch.id)
    )
    return [_info(watch, source_id) for watch, source_id in db.execute(query)]


@router.get("/watches/{watch_id}")
def get_watch(watch: OwnedWatch, db: Database) -> WatchInfo:
    return _info(watch, _source_id(db, watch))


@router.get("/watches/{watch_id}/details")
def watch_details(watch: OwnedWatch, db: Database) -> WatchDetails:
    source_id = _source_id(db, watch)
    source = db.get(Source, source_id)
    info = _public_source(source)
    result = db.execute(
        select(ObservationRecord, WatchState.check_count)
        .join(WatchState)
        .where(WatchState.watch_id == watch.id, WatchState.source_id == source_id)
        .options(
            load_only(
                ObservationRecord.fetched_at,
                ObservationRecord.status,
                ObservationRecord.error_reason,
            )
        )
    ).one_or_none()
    last, check_count = result if result else (None, 0)
    if watch.status == "paused":
        state, next_check = "paused", None
    elif info is None:
        state, next_check = "unavailable", None
    else:
        state, next_check = estimate_check(db, watch, source, last)
    return WatchDetails(
        watch=_info(watch, source_id),
        source=info,
        state=state,
        last_check_at=last.fetched_at if last else None,
        check_count=check_count,
        last_error=last.error_reason if last else None,
        next_check_at=next_check,
    )


@router.get("/watches/{watch_id}/events")
def history(
    watch: OwnedWatch,
    db: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[EventInfo]:
    rows = db.scalars(
        select(EventRecord)
        .where(EventRecord.watch_id == watch.id, EventRecord.user_id == watch.user_id)
        .order_by(EventRecord.created_at.desc(), EventRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        EventInfo(id=row.id, created_at=row.created_at, evidence=row.evidence)
        for row in rows
    ]


@router.patch("/watches/{watch_id}")
def edit_watch(patch: WatchPatch, watch: OwnedWatch, db: Database) -> WatchInfo:
    source_id = _source_id(db, watch)
    draft = WatchDraft(
        source_id=source_id,
        interval_seconds=patch.interval_seconds or watch.interval_seconds,
        condition=patch.condition or watch.condition_json,
        alert_policy=watch.alert_policy
        | (
            patch.alert_policy.model_dump(exclude_unset=True)
            if patch.alert_policy
            else {}
        ),
    )
    # A user can still stop a watch if its source loses approval.
    if patch.model_fields_set != {"status"} or patch.status != "paused":
        _validate(db, draft)
    watch.interval_seconds = draft.interval_seconds
    condition = draft.condition.model_dump(mode="json")
    if condition != watch.condition_json:
        # Keep the last processed time so an old result cannot seed the new rule.
        db.execute(
            update(WatchState)
            .where(WatchState.watch_id == watch.id)
            .values(baseline=None, last_match=None)
        )
        watch.condition_json = condition
    watch.alert_policy = draft.alert_policy.model_dump()
    watch.status = patch.status or watch.status
    if patch.interval_seconds is not None or patch.status is not None:
        sync_schedule(db, source_id)
    result = _info(watch, source_id)
    db.commit()
    return result


@router.delete("/watches/{watch_id}", status_code=204)
def delete_watch(watch: OwnedWatch, db: Database) -> None:
    source_id = _source_id(db, watch)
    db.delete(watch)
    sync_schedule(db, source_id)
    db.commit()
