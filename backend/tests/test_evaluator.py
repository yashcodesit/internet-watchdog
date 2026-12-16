from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import TypeAdapter, ValidationError

from app.adapters.base import observe
from app.adapters.html import HtmlAdapter
from app.evaluator.conditions import (
    Condition,
    KeywordAppears,
    NumericThreshold,
    Stock,
    TextChanged,
)
from app.evaluator.matching import Outcome, evaluate
from app.schemas.observation import CheckContext, FailedCheck, Item, Observation

CONTEXT = CheckContext(
    source_id=UUID(int=1),
    source_url="https://campus.example/notices",
    fetched_at=datetime(2026, 12, 16, tzinfo=UTC),
)
KEYWORD = KeywordAppears(keyword="results declared")
PRICE = NumericThreshold(
    operator="lt", threshold="50000", currency="INR", require_in_stock=True
)


def snapshot(*items):
    return Observation(**CONTEXT.model_dump(), items=items)


def test_first_read_is_a_baseline_even_with_keyword():
    current = snapshot(Item(text="Results declared"))
    assert evaluate(KEYWORD, current) == (Outcome.BASELINE,)
    assert evaluate(TextChanged(), current) == (Outcome.BASELINE,)


def test_keyword_appears_once_in_visible_html():
    body = (Path(__file__).parent / "fixtures/notices.html").read_bytes()
    initial = observe(HtmlAdapter(), CONTEXT, body)
    updated = observe(
        HtmlAdapter(), CONTEXT, body.replace(b"today", b"RESULTS   Declared")
    )
    assert evaluate(KEYWORD, updated, initial) == (Outcome.MATCH,)
    assert evaluate(KEYWORD, updated, updated) == (Outcome.NO_MATCH,)
    assert evaluate(KEYWORD, initial, updated) == (Outcome.NO_MATCH,)
    assert evaluate(TextChanged(), updated, initial) == (Outcome.MATCH,)


def test_text_ignores_whitespace_unicode_composition_and_price():
    old = snapshot(Item(text="Café opens", value=1))
    new = snapshot(Item(text="Cafe\u0301   opens", value=2))
    assert evaluate(TextChanged(), new, old) == (Outcome.NO_MATCH,)


def test_feed_reordering_and_new_entry():
    a = Item(external_id="a", title="Applications open")
    b = Item(external_id="b", title="Results declared")
    c = Item(external_id="c", title="Results declared today")
    old, new = snapshot(a, b), snapshot(b, a, c)
    assert evaluate(TextChanged(), new, old) == (
        Outcome.NO_MATCH,
        Outcome.NO_MATCH,
        Outcome.BASELINE,
    )
    assert evaluate(KEYWORD, new, old) == (
        Outcome.NO_MATCH,
        Outcome.NO_MATCH,
        Outcome.MATCH,
    )


def test_match_by_link_without_crossing_title_and_body():
    link = "https://campus.example/post"
    old = snapshot(Item(link=link, title="Exam", text="Today"))
    new = snapshot(Item(link=link, title="Results", text="Declared today"))
    assert evaluate(KEYWORD, new, old) == (Outcome.NO_MATCH,)
    assert evaluate(TextChanged(), new, old) == (Outcome.MATCH,)


@pytest.mark.parametrize("rule", [TextChanged(), KEYWORD])
def test_missing_fields_and_duplicate_keys_are_unknown(rule):
    a = Item(external_id="a", title="Exam", text="Results declared")
    partial = Item(external_id="a", title="Exam")
    assert evaluate(rule, snapshot(partial), snapshot(a)) == (Outcome.UNKNOWN,)
    assert evaluate(rule, snapshot(a), snapshot(partial, partial)) == (Outcome.UNKNOWN,)
    assert evaluate(rule, snapshot(a, a), snapshot(a)) == (Outcome.UNKNOWN,) * 2
    assert evaluate(rule, snapshot(Item(value=0)), snapshot(Item(value=1))) == (
        Outcome.UNKNOWN,
    )


def test_different_sources_cannot_establish_change():
    old = snapshot(Item(text="Yesterday"))
    new = old.model_copy(update={"source_id": UUID(int=2)})
    with pytest.raises(ValueError, match="different sources"):
        evaluate(TextChanged(), new, old)


@pytest.mark.parametrize(
    "amount,stock,currency,expected",
    [
        ("49999", True, "INR", Outcome.MATCH),
        ("49999.999999999999999999999999999999", True, "INR", Outcome.MATCH),
        ("50000", True, "INR", Outcome.NO_MATCH),
        ("50001", True, "INR", Outcome.NO_MATCH),
        ("0", True, "INR", Outcome.MATCH),
        ("49999", False, "INR", Outcome.NO_MATCH),
        ("49999", None, "INR", Outcome.UNKNOWN),
        ("49999", True, "USD", Outcome.UNKNOWN),
        ("49999", True, None, Outcome.UNKNOWN),
        (None, True, None, Outcome.UNKNOWN),
    ],
)
def test_price_requires_matching_currency_and_stock(amount, stock, currency, expected):
    current = snapshot(Item(value=amount, currency=currency, in_stock=stock))
    assert evaluate(PRICE, current) == (expected,)


@pytest.mark.parametrize(
    "op,expected",
    [
        ("lt", Outcome.NO_MATCH),
        ("lte", Outcome.MATCH),
        ("gt", Outcome.NO_MATCH),
        ("gte", Outcome.MATCH),
    ],
)
def test_unitless_boundary(op, expected):
    rule = NumericThreshold(operator=op, threshold=-1)
    assert evaluate(rule, snapshot(Item(value=-1))) == (expected,)


def test_stock_unknown_is_neither_available_nor_sold_out():
    current = snapshot(Item(in_stock=True), Item(in_stock=False), Item(title="Unknown"))
    assert evaluate(Stock(), current) == (
        Outcome.MATCH,
        Outcome.NO_MATCH,
        Outcome.UNKNOWN,
    )
    assert evaluate(Stock(in_stock=False), current) == (
        Outcome.NO_MATCH,
        Outcome.MATCH,
        Outcome.UNKNOWN,
    )


@pytest.mark.parametrize("rule", [TextChanged(), KEYWORD, PRICE, Stock()])
def test_failed_checks_produce_no_matches_and_rules_round_trip(rule):
    failed = FailedCheck(**CONTEXT.model_dump(), reason="fetch")
    assert evaluate(rule, failed) == ()
    assert TypeAdapter(Condition).validate_json(rule.model_dump_json()) == rule


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "keyword_appears", "keyword": "  "},
        {"kind": "stock", "in_stock": "false"},
        {"kind": "text_changed", "extra": 1},
        {"kind": "numeric_threshold", "operator": "lt", "threshold": "NaN"},
        {
            "kind": "numeric_threshold",
            "operator": "lt",
            "threshold": -1,
            "currency": "INR",
        },
        {"kind": "numeric_threshold", "operator": "bad", "threshold": 10},
    ],
)
def test_invalid_condition_rejected(data):
    with pytest.raises(ValidationError):
        TypeAdapter(Condition).validate_python(data)
