import operator
from collections import Counter
from enum import Enum
from unicodedata import normalize

from app.evaluator.conditions import (
    Condition,
    KeywordAppears,
    NumericThreshold,
    ResultDeclared,
    Stock,
)
from app.schemas.observation import CheckResult, FailedCheck, Item, Observation

_COMPARE = {
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
}


class Outcome(Enum):
    MATCH = "match"
    NO_MATCH = "no_match"
    UNKNOWN = "unknown"
    BASELINE = "baseline"


def _result(matched: bool) -> Outcome:
    return Outcome.MATCH if matched else Outcome.NO_MATCH


def _normalize(value: str) -> str:
    return normalize("NFC", " ".join(value.split()))


def _contains(rule: KeywordAppears, item: Item) -> bool:
    phrase = _normalize(rule.keyword).casefold()
    return any(
        phrase in _normalize(value).casefold()
        for value in (item.title, item.text)
        if value
    )


type ItemKey = tuple[str, str] | None


def item_key(item: Item) -> ItemKey:
    if item.external_id:
        return ("id", item.external_id)
    if item.link:
        return ("url", str(item.link))
    return None


def _evaluate_item(rule: Condition, item: Item, prior: Item | None) -> Outcome:
    if isinstance(rule, ResultDeclared):
        if item.notice_status is None or not item.link:
            return Outcome.UNKNOWN
        if prior is None:
            return Outcome.BASELINE
        return _result(
            item.notice_status == "declared" and prior.notice_status != "declared"
        )
    if isinstance(rule, Stock):
        if item.in_stock is None:
            return Outcome.UNKNOWN
        return _result(item.in_stock == rule.in_stock)

    if isinstance(rule, NumericThreshold):
        if item.value is None or item.currency != rule.currency:
            return Outcome.UNKNOWN
        if rule.require_in_stock:
            if item.in_stock is None:
                return Outcome.UNKNOWN
            if not item.in_stock:
                return Outcome.NO_MATCH
        return _result(_COMPARE[rule.operator](item.value, rule.threshold))

    fields = (item.title, item.text)
    if not any(fields):
        return Outcome.UNKNOWN
    if prior is None:
        return Outcome.BASELINE
    old = (prior.title, prior.text)
    # A missing field cannot establish either absence or a change.
    if any((a is None) != (b is None) for a, b in zip(old, fields)):
        return Outcome.UNKNOWN
    if isinstance(rule, KeywordAppears):
        return _result(_contains(rule, item) and not _contains(rule, prior))
    before = tuple(_normalize(value) for value in old if value)
    after = tuple(_normalize(value) for value in fields if value)
    return _result(before != after)


def evaluate(
    rule: Condition, current: CheckResult, previous: Observation | None = None
) -> tuple[Outcome, ...]:
    """Return one outcome per current item in source order. Failed checks have none."""
    if isinstance(current, FailedCheck):
        return ()
    if previous is not None and previous.source_id != current.source_id:
        raise ValueError("Cannot compare observations from different sources")
    return evaluate_items(rule, current.items, previous.items if previous else ())


def evaluate_items(
    rule: Condition, items: tuple[Item, ...], previous: tuple[Item, ...]
) -> tuple[Outcome, ...]:
    """Compare items with the last usable facts retained for this source."""
    if not previous or isinstance(rule, (Stock, NumericThreshold)):
        return tuple(_evaluate_item(rule, item, None) for item in items)

    # Never pair feed items by position. Anonymous singleton pages can be compared.
    prior_by_key: dict[ItemKey, Item | None] = {}
    for item in previous:
        key = item_key(item)
        prior_by_key[key] = item if key not in prior_by_key else None

    counts = Counter(map(item_key, items))
    previous_keys = {key[0] if key else None for key in prior_by_key}
    outcomes = []
    for item in items:
        key = item_key(item)
        if counts[key] > 1 or (key is None and (len(previous) != 1 or len(items) != 1)):
            outcomes.append(Outcome.UNKNOWN)
        elif key in prior_by_key and prior_by_key[key] is None:
            outcomes.append(Outcome.UNKNOWN)
        elif (
            isinstance(rule, (KeywordAppears, ResultDeclared))
            and key is not None
            and key not in prior_by_key
            and previous_keys == {key[0]}
            and (item.title or item.text)
        ):
            if isinstance(rule, ResultDeclared):
                outcomes.append(
                    _result(item.notice_status == "declared" and item.link is not None)
                )
            else:
                outcomes.append(_result(_contains(rule, item)))
        else:
            outcomes.append(_evaluate_item(rule, item, prior_by_key.get(key)))
    return tuple(outcomes)
