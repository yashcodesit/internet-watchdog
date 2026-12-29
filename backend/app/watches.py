"""Authenticated management of single-source watches."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import load_only

from app.adapters.notices import BOARDS
from app.auth import CurrentUser, owned_watch
from app.database import Database
from app.evaluator.conditions import AlertPolicy, Condition
from app.fetcher import FetchError, validate_url
from app.models import (
    EventRecord,
    ObservationRecord,
    PriceSeries,
    Source,
    Watch,
    WatchSource,
    WatchState,
)
from app.monitor import Event
from app.notifications.templates import headline_for
from app.prices import listing_key
from app.websites import MINIMUM, website_url
from app.worker.scheduler import estimate_check, sync_schedule

router = APIRouter(tags=["watches"])
OwnedWatch = Annotated[Watch, Depends(owned_watch)]
Interval = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
Status = Literal["active", "paused"]

# The current generic parsers only extract text. Structured adapters can
# declare additional capabilities here when they are implemented.
_KINDS = {
    "official_notice": ("result_declared", "admission_open"),
    "html": ("keyword_appears", "text_changed"),
    "rss": ("keyword_appears", "text_changed"),
}


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SettingsDraft(Payload):
    condition: Condition
    interval_seconds: Interval
    alert_policy: AlertPolicy = Field(default_factory=AlertPolicy)


class WatchDraft(SettingsDraft):
    source_id: UUID


class WebsiteDraft(SettingsDraft):
    url: str = Field(max_length=2048)
    authorized: Literal[True]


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


class CheckStats(BaseModel):
    count: int
    checked_at: datetime | None
    failed: bool
    comparison: str | None = None


class WatchRow(WatchInfo):
    stats: CheckStats | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class WatchDetails(BaseModel):
    watch: WatchInfo
    source: SourceInfo | None
    state: str
    last_check_at: datetime | None
    check_count: int
    latest_report: dict | None = None
    product_status: str | None = None
    price_history: list[dict] = Field(default_factory=list)
    last_error: str | None
    next_check_at: datetime | None


class EventInfo(BaseModel):
    id: UUID
    created_at: datetime
    evidence: Event


def _public_source(source: Source) -> SourceInfo | None:
    if source.adapter == "official_notice" and source.canonical_url not in BOARDS:
        return None
    if not source.permitted or source.adapter not in _KINDS:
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
        condition_kinds=_KINDS[source.adapter]
        + (("numeric_threshold", "stock") if source.custom else ()),
    )


def _subscriptions(user_id: UUID):
    return select(WatchSource.source_id).join(Watch).where(Watch.user_id == user_id)


def _validate(db: Database, draft: WatchDraft, user_id: UUID) -> SourceInfo:
    source = db.get(Source, draft.source_id, with_for_update={"read": True})
    if source and source.custom:
        if not db.scalar(
            _subscriptions(user_id).where(WatchSource.source_id == source.id)
        ):
            raise HTTPException(404, "Source unavailable")
        _check_price(draft)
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
        select(Source)
        .where(
            Source.enabled,
            ~Source.access_policy.contains({"custom_website": True})
            | Source.id.in_(_subscriptions(user.id)),
        )
        .order_by(Source.canonical_url)
    )
    return [info for row in rows if (info := _public_source(row)) is not None]


@router.post("/watches/preview")
def preview(draft: WatchDraft, user: CurrentUser, db: Database) -> Preview:
    """Validate configuration without a network request or a database write."""
    return Preview(**draft.model_dump(), source=_validate(db, draft, user.id))


def _check_price(draft: SettingsDraft):
    rule = draft.condition
    if rule.kind == "numeric_threshold" and (
        not rule.currency
        or rule.threshold > 10**15
        or rule.threshold.as_tuple().exponent < -8
    ):
        raise HTTPException(422, "Use a currency and a valid price target.")


@router.post("/websites/preview")
def preview_website(
    draft: WebsiteDraft, user: CurrentUser, db: Database
) -> WebsiteDraft:
    draft.url = website_url(draft.url)
    if draft.condition.kind in _KINDS["official_notice"]:
        raise HTTPException(
            422, "Notice rules require a supported official notice board."
        )
    if draft.interval_seconds < MINIMUM:
        raise HTTPException(
            422, "Custom websites require at least 15 minutes between checks."
        )
    _check_price(draft)
    source = db.scalar(select(Source).where(Source.canonical_url == draft.url))
    if source and (not source.custom or not source.permitted):
        raise HTTPException(
            422, "This URL is reserved. Choose it from the catalogue if available."
        )
    return draft


@router.post("/websites", status_code=201)
def create_website(draft: WebsiteDraft, user: CurrentUser, db: Database) -> WatchInfo:
    preview_website(draft, user, db)
    db.execute(
        insert(Source)
        .values(
            canonical_url=draft.url,
            adapter="html",
            enabled=True,
            minimum_interval_seconds=MINIMUM,
            access_policy={
                "custom_website": True,
                "authorized": True,
                "reviewed": False,
            },
        )
        .on_conflict_do_nothing(index_elements=[Source.canonical_url])
    )
    source = db.scalar(
        select(Source)
        .where(Source.canonical_url == draft.url)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if (
        not source.custom
        or not source.permitted
        or draft.interval_seconds < source.minimum_interval_seconds
    ):
        raise HTTPException(422, "Website unavailable at this interval.")
    return _save(
        WatchDraft(
            source_id=source.id, **draft.model_dump(exclude={"url", "authorized"})
        ),
        user,
        db,
    )


@router.post("/watches", status_code=201)
def create_watch(draft: WatchDraft, user: CurrentUser, db: Database) -> WatchInfo:
    _validate(db, draft, user.id)
    return _save(draft, user, db)


def _save(draft: WatchDraft, user: CurrentUser, db: Database) -> WatchInfo:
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
def list_watches(
    user: CurrentUser, db: Database, account: UUID | None = None
) -> list[WatchRow]:
    if account is not None and account != user.id:
        raise HTTPException(403, "Account changed")
    query = (
        select(
            Watch,
            WatchSource.source_id,
            WatchState.check_count,
            WatchState.latest_report["status"].astext,
            ObservationRecord.fetched_at,
            ObservationRecord.status,
        )
        .select_from(Watch)
        .join(WatchSource)
        .outerjoin(
            WatchState,
            (WatchState.watch_id == WatchSource.watch_id)
            & (WatchState.source_id == WatchSource.source_id),
        )
        .outerjoin(
            ObservationRecord,
            ObservationRecord.id == WatchState.last_processed_observation_id,
        )
        .where(Watch.user_id == user.id)
        .order_by(Watch.created_at.desc(), Watch.id)
    )
    return [
        WatchRow(
            **_info(watch, source_id).model_dump(),
            stats=CheckStats(
                count=count,
                comparison=comparison,
                checked_at=at,
                failed=status == "error",
            )
            if count
            else None,
        )
        for watch, source_id, count, comparison, at, status in db.execute(query)
    ]


@router.get("/watches/{watch_id}")
def get_watch(watch: OwnedWatch, db: Database) -> WatchInfo:
    return _info(watch, _source_id(db, watch))


@router.get("/watches/{watch_id}/details")
def watch_details(watch: OwnedWatch, db: Database) -> WatchDetails:
    source_id = _source_id(db, watch)
    source = db.get(Source, source_id)
    info = _public_source(source)
    result = db.execute(
        select(ObservationRecord, WatchState.check_count, WatchState.latest_report)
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
    last, check_count, report = result if result else (None, 0, None)
    if watch.status == "paused":
        state, next_check = "paused", None
    elif info is None:
        state, next_check = "unavailable", None
    else:
        state, next_check = estimate_check(db, watch, source, last)
    product_status = None
    rule = watch.condition_json
    if last and last.status == "ok" and rule["kind"] in ("numeric_threshold", "stock"):
        item = ObservationRecord.normalized_data["items"][0]
        value, currency, available = db.execute(
            select(
                item["value"].astext, item["currency"].astext, item["in_stock"].astext
            ).where(ObservationRecord.id == last.id)
        ).one()
        if rule["kind"] == "numeric_threshold" and not value:
            product_status = (
                "No single structured product price found on the last check."
            )
        elif rule["kind"] == "numeric_threshold" and currency != rule["currency"]:
            product_status = (
                f"Found {currency} {value}. Edit your currency to match this page."
            )
        elif (
            rule["kind"] == "stock" or rule.get("require_in_stock")
        ) and available is None:
            product_status = "Stock availability was missing on the last check."
        else:
            facts = [f"{currency} {value}"] if value else []
            if available is not None:
                facts.append("In stock" if available == "true" else "Out of stock")
            product_status = " · ".join(facts)
    history = None
    if info and rule["kind"] == "numeric_threshold":
        key = listing_key({"direct": True, "url": info.canonical_url})
        history = db.get(PriceSeries, (watch.user_id, key, rule["currency"]))
    return WatchDetails(
        price_history=history.points if history else [],
        watch=_info(watch, source_id),
        source=info,
        state=state,
        last_check_at=last.fetched_at if last else None,
        check_count=check_count,
        latest_report=report,
        product_status=product_status,
        last_error=last.error_reason if last else None,
        next_check_at=next_check,
    )


class AlertSummary(BaseModel):
    id: UUID
    read: bool
    watch_id: UUID
    at: datetime
    source: str
    headline: str
    detail: str


class ReadAlerts(Payload):
    account: UUID
    ids: list[UUID] = Field(min_length=1, max_length=30)


@router.post("/alerts/read", status_code=204)
def read_alerts(payload: ReadAlerts, user: CurrentUser, db: Database) -> None:
    if payload.account != user.id:
        raise HTTPException(403, "Account changed")
    # Only acknowledge events the client saw, even if a new one just arrived.
    db.execute(
        update(EventRecord)
        .where(
            EventRecord.user_id == user.id,
            EventRecord.id.in_(payload.ids),
            EventRecord.read_at.is_(None),
        )
        .values(read_at=func.now())
    )
    db.commit()


@router.get("/alerts")
def alerts(
    user: CurrentUser, db: Database, account: UUID | None = None
) -> list[AlertSummary]:
    if account is not None and account != user.id:
        raise HTTPException(403, "Account changed")
    rows = db.scalars(
        select(EventRecord)
        .where(EventRecord.user_id == user.id)
        .order_by(EventRecord.created_at.desc(), EventRecord.id.desc())
        .limit(30)
    )
    result = []
    for row in rows:
        event = Event.model_validate(row.evidence)
        item = event.after
        detail = item.title or item.text or ""
        if event.changes:
            detail = event.changes[0]
        elif item.value is not None:
            detail = f"{item.currency or ''} {item.value}".strip()
        result.append(
            AlertSummary(
                id=row.id,
                read=row.read_at is not None,
                watch_id=row.watch_id,
                at=event.observed_at,
                source=str(event.source_url),
                headline=headline_for(event),
                detail=detail[:180],
            )
        )
    return result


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
        _validate(db, draft, watch.user_id)
    watch.interval_seconds = draft.interval_seconds
    condition = draft.condition.model_dump(mode="json")
    if condition != watch.condition_json:
        # Keep the last processed time so an old result cannot seed the new rule.
        db.execute(
            update(WatchState)
            .where(WatchState.watch_id == watch.id)
            .values(baseline=None, last_match=None, latest_report=None)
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
