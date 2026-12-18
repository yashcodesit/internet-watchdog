"""One source check and in-memory event decisions for one watch."""

import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid5

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    HttpUrl,
    ValidationError,
    computed_field,
)

from app.adapters.base import SourceAdapter, observe
from app.changes import describe
from app.evaluator.conditions import Condition, NumericThreshold, Stock, TextChanged
from app.evaluator.matching import ItemKey, Outcome, evaluate_items, item_key
from app.fetcher import FetchError, fetch
from app.schemas.observation import CheckContext, CheckResult, FailedCheck, Item


async def check_source(
    context: CheckContext, adapter: SourceAdapter, *, allowed_urls: frozenset[str]
) -> CheckResult:
    """Use the final reviewed URL as the base for relative entry links."""
    try:
        document = await fetch(str(context.source_url), allowed_urls=allowed_urls)
    except FetchError as error:
        blocked = error.code == "blocked" or error.status in (401, 403)
        return FailedCheck(
            **context.model_dump(), reason="blocked" if blocked else "fetch"
        )
    try:
        final_url = HttpUrl(document.url)
    except ValidationError:
        return FailedCheck(**context.model_dump(), reason="blocked")
    return observe(
        adapter, context.model_copy(update={"source_url": final_url}), document.body
    )


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    dedupe_key: UUID
    watch_id: UUID
    source_id: UUID
    source_url: HttpUrl
    condition: Condition
    observed_at: datetime
    previous_at: datetime | None
    before: Item | None
    after: Item

    @computed_field
    @property
    def changes(self) -> list[str]:
        if self.before and isinstance(self.condition, TextChanged):
            return describe(self.before, self.after, self.condition.include_product)
        return []


@dataclass(frozen=True)
class Baseline:
    item: Item
    observed_at: AwareDatetime
    outcome: Outcome
    emitted: bool


class Snapshot(BaseModel):
    """Portable item state. The database stores check ordering separately."""

    version: Literal[1] = 1
    items: tuple[Baseline, ...]


@dataclass(frozen=True)
class Decision:
    outcomes: tuple[Outcome, ...] = ()
    events: tuple[Event, ...] = ()
    skipped: str | None = None


class Monitor:
    """Process checks chronologically. Create a new monitor when a rule changes."""

    def __init__(
        self,
        watch_id: UUID,
        source_id: UUID,
        rule: Condition,
        *,
        alert_initial: bool = False,
        rearm: bool = True,
        snapshot: Snapshot | None = None,
        last_check: datetime | None = None,
    ):
        self.watch_id = watch_id
        self.source_id = source_id
        self.rule = rule
        self.alert_initial = alert_initial
        self.rearm = rearm
        self._last_check = last_check
        self._baseline: dict[ItemKey, Baseline] = (
            {item_key(entry.item): entry for entry in snapshot.items}
            if snapshot
            else {}
        )

    def snapshot(self) -> Snapshot:
        return Snapshot(items=tuple(self._baseline.values()))

    def process(self, check: CheckResult) -> Decision:
        if check.source_id != self.source_id:
            raise ValueError("Check belongs to another source")
        if self._last_check is not None and check.fetched_at <= self._last_check:
            return Decision(skipped="stale")
        self._last_check = check.fetched_at
        if isinstance(check, FailedCheck):
            return Decision(skipped=check.reason)

        prior = tuple(state.item for state in self._baseline.values())
        outcomes = list(evaluate_items(self.rule, check.items, prior))
        counts = Counter(map(item_key, check.items))
        events = []
        for index, item in enumerate(check.items):
            key = item_key(item)
            if counts[key] > 1 or (key is None and len(check.items) > 1):
                outcomes[index] = Outcome.UNKNOWN
            outcome = outcomes[index]
            if outcome is Outcome.UNKNOWN:
                continue
            old = self._baseline.get(key)
            emitted = old is not None and old.emitted
            if outcome is Outcome.MATCH and (self.rearm or not emitted):
                if self._should_emit(old):
                    events.append(self._event(check, item, old))
                    emitted = True
            self._baseline[key] = Baseline(item, check.fetched_at, outcome, emitted)
        return Decision(tuple(outcomes), tuple(events))

    def _should_emit(self, old: Baseline | None) -> bool:
        # Text and keyword matches already represent transitions.
        if not isinstance(self.rule, (NumericThreshold, Stock)):
            return True
        return self.alert_initial if old is None else old.outcome is Outcome.NO_MATCH

    def _event(self, check: CheckContext, item: Item, old: Baseline | None) -> Event:
        identity = (str(self.source_id), item_key(item), check.fetched_at.isoformat())
        return Event(
            dedupe_key=uuid5(
                self.watch_id, json.dumps(identity, separators=(",", ":"))
            ),
            watch_id=self.watch_id,
            source_id=self.source_id,
            source_url=check.source_url,
            condition=self.rule,
            observed_at=check.fetched_at,
            previous_at=old.observed_at if old else None,
            before=old.item if old else None,
            after=item,
        )
