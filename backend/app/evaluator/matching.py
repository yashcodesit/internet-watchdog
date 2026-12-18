import operator
import re
from collections import Counter
from enum import Enum
from unicodedata import normalize

from app.evaluator.conditions import (
    Condition,
    KeywordAppears,
    NoticeRule,
    NumericThreshold,
    Stock,
    TextChanged,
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


def contains_keyword(rule: KeywordAppears, item: Item) -> bool:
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


def _words(text: str) -> str:
    tokens = " ".join(re.findall(r"[^\W_]+", normalize("NFKC", text).casefold()))
    tokens = re.sub(r"\bclass xii\b", "class 12", tokens)
    return re.sub(r"\bclass x\b", "class 10", tokens)


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_PUBLICATION_DATE = re.compile(
    rf"\b(?:\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}|"
    rf"(?:{_DAY} {_MONTH}|{_MONTH} {_DAY}),? \d{{4}})\b",
    re.I,
)


def _exam_year(match: re.Match[str]) -> str:
    start, end = match.groups()
    following = str(int(start) + 1)
    return following if end in (following, following[-2:]) else match.group()


def matches_notice(rule: NoticeRule, item: Item) -> bool:
    status = "declared" if rule.kind == "result_declared" else "admission_open"
    if item.notice_status != status or not item.link or not item.title:
        return False
    # A publication timestamp does not identify the exam cycle.
    text = _PUBLICATION_DATE.sub("", item.title)
    if rule.kind == "result_declared":
        text = re.sub(
            r"\b((?:19|20|21)\d{2})\s*[-–—/]\s*(\d{2}|\d{4})\b", _exam_year, text
        )
    title = _words(text)
    if rule.exam:
        exam = _words(rule.exam)
        if not exam or f" {exam} " not in f" {title} ":
            return False
    if rule.year and set(re.findall(r"\b(?:19|20|21)\d{2}\b", title)) != {
        str(rule.year)
    }:
        return False
    if rule.session:
        if re.search(
            r"\bsession[ -]+(?:\d+|[iv]+)\s*(?:and|&|/|,)\s*(?:\d{1,2}|[iv]+)\b",
            text,
            re.I,
        ):
            return False
        roman = {"i": 1, "ii": 2, "iii": 3, "iv": 4}
        sessions = re.findall(r"\bsession (?:no )?([0-9]{1,2}|i{1,3}|iv)\b", title)
        if {int(s) if s.isdigit() else roman[s] for s in sessions} != {rule.session}:
            return False
    return True


def _evaluate_item(rule: Condition, item: Item, prior: Item | None) -> Outcome:
    if isinstance(rule, NoticeRule):
        if item.notice_status is None or not item.link:
            return Outcome.UNKNOWN
        if prior is None:
            return Outcome.BASELINE
        return _result(matches_notice(rule, item) and not matches_notice(rule, prior))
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
    if (
        isinstance(rule, TextChanged)
        and prior.text
        and item.text
        and not prior.external_id
        and item.link
        and (prior.title is None) != (item.title is None)
    ):
        return Outcome.MATCH
    # A missing field cannot establish either absence or a change.
    if any((a is None) != (b is None) for a, b in zip(old, fields)):
        return Outcome.UNKNOWN
    if isinstance(rule, KeywordAppears):
        return _result(
            contains_keyword(rule, item) and not contains_keyword(rule, prior)
        )
    before = tuple(_normalize(value) for value in old if value)
    after = tuple(_normalize(value) for value in fields if value)
    if prior.page is not None and item.page is not None:
        if prior.page != item.page or (
            rule.include_product
            and (prior.value, prior.currency, prior.in_stock)
            != (item.value, item.currency, item.in_stock)
        ):
            return Outcome.MATCH
    if not rule.include_product:
        return _result(before != after)
    price_changed = (
        prior.value is not None
        and item.value is not None
        and (prior.currency, prior.value) != (item.currency, item.value)
    )
    stock_changed = (
        prior.in_stock is not None
        and item.in_stock is not None
        and prior.in_stock != item.in_stock
    )
    return _result(before != after or price_changed or stock_changed)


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
            isinstance(rule, (KeywordAppears, NoticeRule))
            and key is not None
            and key not in prior_by_key
            and previous_keys == {key[0]}
            and (item.title or item.text)
        ):
            if isinstance(rule, NoticeRule):
                outcomes.append(_result(matches_notice(rule, item)))
            else:
                outcomes.append(_result(contains_keyword(rule, item)))
        else:
            outcomes.append(_evaluate_item(rule, item, prior_by_key.get(key)))
    return tuple(outcomes)
