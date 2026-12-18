from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.adapters.base import observe
from app.adapters.notices import NoticeAdapter, classify
from app.evaluator.conditions import ResultDeclared
from app.monitor import Monitor
from app.notifications.templates import render
from app.schemas.observation import CheckContext, FailedCheck
from app.worker.checks import ADAPTERS

FIXTURES = Path(__file__).parent / "fixtures"
CBSE = "https://www.cbse.gov.in/cbsenew/cbse.html"
NTA = "https://nta.ac.in/"


@pytest.mark.parametrize(
    ("title", "status"),
    [
        ("Results declared?", "uncertain"),
        ("Results not declared", "uncertain"),
        ("Results expected to be announced soon", "uncertain"),
        ("NTA releases answer key ahead of results", "uncertain"),
        ("Fake press release: results declared", "uncertain"),
        ("Results to be declared tomorrow", "scheduled"),
        ("Results declared next week", "scheduled"),
        ("NTA announces the date of results", "scheduled"),
        ("Results declaration schedule", "scheduled"),
        ("Registration opens", "other"),
        ("Press Release : CBSE Declares Class X Examination Results", "declared"),
        ("JEE Main scores have been released", "declared"),
    ],
)
def test_headlines(title, status):
    assert classify(title) == status


def run_board(url):
    source_id = uuid4()
    monitor = Monitor(uuid4(), source_id, ResultDeclared())

    def step(day, body):
        context = CheckContext(
            source_id=source_id,
            source_url=url,
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=day),
        )
        check = observe(ADAPTERS["official_notice"](), context, body)
        return monitor.process(check)

    return step


def test_cbse_edited_notice_and_failed_read():
    step = run_board(CBSE)
    planned = (FIXTURES / "cbse_scheduled.html").read_bytes()
    pending = planned.replace(b"will be declared tomorrow", b"expected soon")
    actual = planned.replace(b"will be declared tomorrow", b"have been declared")
    assert not step(0, planned).events
    assert not step(1, pending).events
    assert step(2, b"<h1>Results declared</h1>").skipped == "parse"
    (event,) = step(3, actual).events
    assert event.before.notice_status == "uncertain"
    assert event.after.notice_status == "declared"
    assert str(event.after.link) == "https://www.cbse.gov.in/cbsenew/notices/xii.pdf"
    assert "Exam result declaration published" in render(event).text
    assert not step(4, actual).events


def test_qualifier_outside_link_prevents_false_alert():
    step = run_board(CBSE)
    planned = (FIXTURES / "cbse_scheduled.html").read_bytes()
    assert not step(0, planned).events
    rumour = planned.replace(b"will be declared tomorrow</a>", b"declared</a> - rumour")
    decision = step(1, rumour)
    assert not decision.events and not decision.skipped


def test_nta_new_notice_and_initial_baseline():
    step = run_board(NTA)
    published = (FIXTURES / "nta_released.html").read_bytes()
    assert not run_board(NTA)(0, published).events
    before = published.replace(b"/jee.pdf", b"/calendar.pdf").replace(
        b"NTA declares JEE Main Session 1 results", b"Exam calendar"
    )
    assert not step(0, before).events
    (event,) = step(1, published).events
    assert "JEE Main" in event.after.title
    assert "Read More" not in event.after.title
    assert not step(2, published).events


def test_wrong_origin_and_ambiguous_links_fail_closed():
    body = (FIXTURES / "cbse_scheduled.html").read_bytes()
    for url, markup in [
        ("https://example.org/", body),
        (CBSE, body.replace(b"notices/xii.pdf", b"https://other.example/results")),
        (CBSE, body.replace(b"calendar.pdf", b"xii.pdf")),
    ]:
        context = CheckContext(
            source_id=uuid4(), source_url=url, fetched_at=datetime.now(UTC)
        )
        assert isinstance(observe(NoticeAdapter(), context, markup), FailedCheck)
