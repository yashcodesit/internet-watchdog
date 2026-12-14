from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import HttpUrl, TypeAdapter, ValidationError

from app.adapters.base import ParseError, observe
from app.schemas.observation import (
    CheckContext,
    CheckResult,
    FailedCheck,
    Item,
    Observation,
)

SOURCE = {
    "source_id": UUID(int=1),
    "source_url": "https://example.org/notices",
    "fetched_at": "2026-12-16T10:30:00+05:30",
}
CONTEXT = CheckContext(**SOURCE)


class FixtureAdapter:
    def parse(self, body: bytes, *, source_url: HttpUrl) -> tuple[Item, ...]:
        if body == b"malformed":
            raise ParseError("private raw content")
        return tuple(
            Item(text=line.decode(), link=source_url) for line in body.splitlines()
        )


def test_adapter_preserves_source_order_and_normalizes_metadata():
    result = observe(FixtureAdapter(), CONTEXT, b"  Notice A  \nNotice B")
    assert isinstance(result, Observation)
    assert result.source_id == SOURCE["source_id"]
    assert result.fetched_at == datetime(2026, 12, 16, 5, tzinfo=UTC)
    assert result.fetched_at.tzinfo == UTC
    assert [item.text for item in result.items] == ["Notice A", "Notice B"]
    assert result.items[0].link == CONTEXT.source_url
    assert result.items[0].in_stock is None
    assert result.items[0].value is None
    assert TypeAdapter(CheckResult).validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize(
    "body,reason", [(b"", "missing_data"), (b" ", "parse"), (b"malformed", "parse")]
)
def test_unusable_documents_return_no_observation(body, reason):
    result = observe(FixtureAdapter(), CONTEXT, body)
    assert result == FailedCheck(**SOURCE, reason=reason)
    assert "items" not in result.model_dump()
    assert "private" not in result.model_dump_json()
    assert TypeAdapter(CheckResult).validate_json(result.model_dump_json()) == result


def test_zero_price_and_false_stock_are_known_facts():
    item = Item(value="0.00", currency="INR", in_stock=False)
    assert item.value == Decimal(0)
    assert item.in_stock is False
    assert Item(in_stock=False).value is None


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"title": " "},
        {"value": "NaN"},
        {"value": "Infinity"},
        {"currency": "INR", "title": "No price"},
        {"value": -1, "currency": "INR"},
        {"value": 1, "currency": "rupees"},
        {"in_stock": "false"},
        {"text": "notice", "link": "file:///secret"},
    ],
)
def test_invalid_items_are_rejected(data):
    with pytest.raises(ValidationError):
        Item(**data)


def test_rejects_naive_time_empty_success_and_failure_with_facts():
    with pytest.raises(ValidationError):
        CheckContext(**{**SOURCE, "fetched_at": datetime(2026, 12, 16)})
    with pytest.raises(ValidationError):
        Observation(**SOURCE, items=())
    with pytest.raises(ValidationError):
        FailedCheck(**SOURCE, reason="blocked", items=(Item(text="blocked"),))


def test_content_hash_ignores_time_and_decimal_scale_but_keeps_exact_changes():
    def price_hash(value, hours=0):
        metadata = {**SOURCE, "fetched_at": CONTEXT.fetched_at + timedelta(hours=hours)}
        return Observation(
            **metadata, items=(Item(value=value, currency="INR"),)
        ).content_hash

    assert price_hash("49999.00") == price_hash("49999", 1)
    assert price_hash("49999") != price_hash("50000")
    assert price_hash("1." + "0" * 28 + "1") != price_hash("1")
