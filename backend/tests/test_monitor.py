from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from app.adapters.base import observe
from app.adapters.html import HtmlAdapter, PublicPageAdapter
from app.demo import main
from app.evaluator.conditions import (
    KeywordAppears,
    NumericThreshold,
    Stock,
    TextChanged,
)
from app.evaluator.matching import Outcome
from app.fetcher import Document, FetchError
from app.monitor import Monitor, check_source
from app.notifications.templates import render
from app.schemas.observation import CheckContext, FailedCheck, Item, Observation

WATCH = UUID(int=1)
SOURCE = UUID(int=2)
URL = "https://campus.example/notices"
PRICE = NumericThreshold(
    operator="lt", threshold=50000, currency="INR", require_in_stock=True
)


def context(minute):
    return CheckContext(
        source_id=SOURCE,
        source_url=URL,
        fetched_at=datetime(2026, 12, 16, tzinfo=UTC) + timedelta(minutes=minute),
    )


def sample(minute, *items):
    return Observation(**context(minute).model_dump(), items=items)


def price(minute, value, available=True):
    return sample(minute, Item(value=value, currency="INR", in_stock=available))


def test_website_summary_ignores_code_and_reports_real_changes():
    monitor = Monitor(WATCH, SOURCE, TextChanged())

    def read(i, body):
        return monitor.process(observe(PublicPageAdapter(), context(i), body)).events

    assert not read(0, b"<h1>Notices</h1><p>Deadline Monday</p>")
    assert not read(
        1,
        b"<style>body{}</style><div>Notices</div><p>Deadline  Monday</p><script>refresh()</script>",
    )
    (added,) = read(2, b"<h1>Notices</h1><p>Deadline Monday</p><p>Results released</p>")
    assert added.changes == ["Added · Results released"]
    assert "Added · Results released" in render(added).text
    (removed,) = read(3, b"<h1>Notices</h1><p>Deadline Monday</p>")
    assert removed.changes == ["Removed · Results released"]
    (edited,) = read(4, b"<h1>Notices</h1><p>Deadline Tuesday</p>")
    assert edited.changes == ["Updated · Deadline Monday → Deadline Tuesday"]


def test_page_assets_and_controls():
    monitor = Monitor(WATCH, SOURCE, TextChanged())

    def read(i, body):
        return monitor.process(observe(PublicPageAdapter(), context(i), body)).events

    assert not read(
        0,
        b'<a href="/old?token=hidden">Download</a><img src="a.png"><button>Order</button>',
    )
    (event,) = read(
        1,
        b'<a href="/new">Download</a><img src="b.png"><button disabled>Order</button>',
    )
    assert {c.split(" · ")[0] for c in event.changes} == {"Control", "Image", "Link"}
    assert "hidden" not in event.model_dump_json()


def test_public_json_summary_and_offer_changes():
    monitor = Monitor(WATCH, SOURCE, TextChanged())

    def read(i, body):
        return monitor.process(observe(PublicPageAdapter(), context(i), body)).events

    assert not read(0, b'{"seatsAvailable":10,"fee":500,"token":"private"}')
    assert not read(1, b'{"fee":500,"seatsAvailable":10}')
    (updated,) = read(2, b'{"fee":500,"seatsAvailable":8}')
    assert updated.changes == ["Seats available · 10 → 8"]
    assert "private" not in updated.model_dump_json()
    monitor = Monitor(WATCH, SOURCE, TextChanged(include_product=True))
    monitor.process(
        sample(0, Item(text="Phone", currency="INR", value=80000, in_stock=False))
    )
    (event,) = monitor.process(
        sample(1, Item(text="Phone", currency="INR", value=74000, in_stock=True))
    ).events
    assert event.changes == [
        "Price · INR 80000 → INR 74000",
        "Availability · Back in stock",
    ]


def test_text_evidence_and_replay():
    first = sample(0, Item(text="Applications open"))
    changed = sample(1, Item(text="Applications closed"))
    keys = []
    for _ in range(2):
        monitor = Monitor(WATCH, SOURCE, TextChanged())
        assert not monitor.process(first).events
        (event,) = monitor.process(changed).events
        keys.append(event.dedupe_key)
        assert event.before == first.items[0]
        assert event.after == changed.items[0]
        assert event.previous_at == first.fetched_at
        assert event.observed_at == changed.fetched_at
        assert str(event.source_url) == URL
        assert monitor.process(changed).skipped == "stale"
        assert monitor.process(first).skipped == "stale"
        assert not monitor.process(sample(2, *changed.items)).events
        assert len(monitor.process(sample(3, *first.items)).events) == 1
    assert keys[0] == keys[1]


@pytest.mark.parametrize("rearm", [True, False])
def test_threshold_only_fires_on_entry(rearm):
    monitor = Monitor(WATCH, SOURCE, PRICE, rearm=rearm)
    assert not monitor.process(price(0, 50000)).events
    (event,) = monitor.process(price(1, 49999)).events
    assert not monitor.process(price(2, 45000)).events
    assert not monitor.process(price(3, 45000, None)).events
    assert not monitor.process(price(4, 45000)).events
    assert not monitor.process(price(5, 51000)).events
    again = monitor.process(price(6, 49999)).events
    assert len(again) == int(rearm)
    if rearm:
        assert again[0].dedupe_key != event.dedupe_key


@pytest.mark.parametrize("initial", [True, False])
def test_stock_initial_policy_and_unknown(initial):
    monitor = Monitor(WATCH, SOURCE, Stock(), alert_initial=initial)
    available = Item(in_stock=True)
    first = monitor.process(sample(0, available))
    assert first.outcomes == (Outcome.MATCH,)
    assert len(first.events) == int(initial)
    assert not monitor.process(sample(1, Item(title="unknown"))).events
    assert not monitor.process(sample(2, available)).events
    assert not monitor.process(sample(3, Item(in_stock=False))).events
    assert len(monitor.process(sample(4, available)).events) == 1


def test_feed_return_and_reorder_do_not_repeat_events():
    monitor = Monitor(WATCH, SOURCE, KeywordAppears(keyword="open"))
    a = Item(external_id="a", title="Open")
    b = Item(external_id="b", title="Open")
    c = Item(external_id="c", title="Open")
    assert not monitor.process(sample(0, a)).events
    events = monitor.process(sample(1, a, b, c)).events
    assert [event.after for event in events] == [b, c]
    assert len({event.dedupe_key for event in events}) == 2
    assert not monitor.process(sample(2, b)).events
    assert not monitor.process(sample(3, c, b, a)).events


def test_ambiguous_and_missing_facts_preserve_prior_item():
    monitor = Monitor(WATCH, SOURCE, TextChanged())
    a = Item(external_id="a", title="Exam", text="Monday")
    b = a.model_copy(update={"text": "Tuesday"})
    monitor.process(sample(0, a))
    assert not monitor.process(sample(1, b, b)).events
    assert not monitor.process(sample(2, Item(external_id="a", title="Exam"))).events
    (event,) = monitor.process(sample(3, b)).events
    assert event.before == a
    assert event.previous_at == context(0).fetched_at


@pytest.mark.parametrize("reason", ["blocked", "fetch", "parse", "missing_data"])
def test_failures_do_not_rearm_or_reset(reason):
    monitor = Monitor(WATCH, SOURCE, PRICE)
    monitor.process(price(0, 55000))
    assert monitor.process(price(1, 49000)).events
    failed = monitor.process(FailedCheck(**context(2).model_dump(), reason=reason))
    assert failed.skipped == reason
    assert not failed.events
    assert not monitor.process(price(3, 49000)).events


def test_wrong_source_rejected_before_state_change():
    monitor = Monitor(WATCH, SOURCE, Stock())
    other = sample(1, Item(in_stock=False)).model_copy(
        update={"source_id": UUID(int=99)}
    )
    with pytest.raises(ValueError):
        monitor.process(other)
    assert not monitor.process(sample(0, Item(in_stock=True))).skipped


@pytest.mark.anyio
async def test_fetch_to_event_with_timeout_and_invalid_body(monkeypatch):
    final = URL + "/latest"
    download = AsyncMock(
        side_effect=[
            Document(final, b"<p>Pending</p>"),
            FetchError("timeout"),
            Document(final, b""),
            Document(final, b"<p>Open</p>"),
            FetchError("http", 403),
            Document(final, b"<p>Open</p>"),
        ]
    )
    monkeypatch.setattr("app.monitor.fetch", download)
    monitor = Monitor(WATCH, SOURCE, KeywordAppears(keyword="Open"))
    results = []
    for minute in range(6):
        check = await check_source(
            context(minute), HtmlAdapter(), allowed_urls=frozenset({URL, final})
        )
        results.append(monitor.process(check))
    assert [len(d.events) for d in results] == [0, 0, 0, 1, 0, 0]
    assert [d.skipped for d in results] == [
        None,
        "fetch",
        "missing_data",
        None,
        "blocked",
        None,
    ]
    (event,) = results[3].events
    assert str(event.source_url) == final
    assert event.before.text == "Pending"
    assert event.after.text == "Open"


def test_offline_cli(capsys):
    main()
    output = capsys.readouterr().out
    assert output.count("events=0") == 4
    assert output.count("events=1") == 1
    assert "Results declared for the winter session" in output
