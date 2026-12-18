from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.adapters.base import observe
from app.adapters.notices import NoticeAdapter, classify
from app.evaluator.conditions import AdmissionOpen, ResultDeclared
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


def run_board(url, rule=None):
    source_id = uuid4()
    monitor = Monitor(uuid4(), source_id, rule or ResultDeclared())

    def step(day, body):
        context = CheckContext(
            source_id=source_id,
            source_url=url,
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=day),
        )
        check = observe(ADAPTERS["official_notice"](), context, body)
        return monitor.process(check)

    return step


def notice(title, slug="exam"):
    return f'<h5>Latest @ NTA</h5><table><tr><td>{title}</td><td><a href="/{slug}.pdf">Read More</a></td></tr></table>'.encode()


@pytest.mark.parametrize(
    "headline",
    [
        "JEE Main 2026 Session II results declared",
        "JEE Main 2027 Session 12 results declared",
        "JEE Main 2027 results declared",
        "JEE Advanced 2027 Session II results declared",
        "JEE Main 2027 Session 2 results expected",
        "JEE Main Session II results declared 02/04/2027",
        "JEE Main Session II results declared April 2, 2027",
        "JEE Main 2027 Session 2 & 3 results declared",
        "JEE Main 2027 Session 1 and Session 2 results declared",
    ],
)
def test_all_filters_must_match_the_same_notice(headline):
    step = run_board(NTA, ResultDeclared(exam="JEE Main", year=2027, session=2))
    assert not step(0, notice("Calendar", "other")).events
    assert not step(1, notice(headline)).events
    (event,) = step(2, notice("JEE (Main) 2027 Session-II results declared")).events
    assert event.condition.session == 2
    assert not step(3, notice("JEE Main 2027 Session 2 results declared")).events


def test_class_number_aliases_preserve_boundaries():
    step = run_board(NTA, ResultDeclared(exam="Class 12"))
    assert not step(0, notice("Calendar")).events
    assert not step(1, notice("Class X results declared")).events
    assert len(step(2, notice("Class XII results declared")).events) == 1


def test_admission_requires_current_opening():
    step = run_board(NTA, AdmissionOpen(exam="CUET UG", year=2027))
    for day, title in enumerate(
        [
            "Exam calendar",
            "CUET UG 2027 applications open tomorrow",
            "CUET UG 2027 registrations have closed",
            "CUET PG 2027 admissions open",
            "CUET UG 2027 results declared",
            "CUET UG 2027 registration open for objections",
            "CUET UG 2027 applications expected to open soon",
            "CUET UG 2027 applications open next Monday",
            "CUET UG 2027 webinar registration open",
        ]
    ):
        assert not step(day, notice(title)).events
    (event,) = step(
        9, notice("CUET (UG) 2027 applications are now open", "apply")
    ).events
    assert "Admissions or registration open" in render(event).text
    assert not step(10, notice("CUET UG 2027 applications open", "apply")).events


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


@pytest.mark.parametrize(
    ("url", "filename", "rule", "wrong"),
    [
        (
            CBSE,
            "cbse_2026_release.html",
            ResultDeclared(exam="Class 12", year=2026),
            ResultDeclared(exam="Class XII", year=2025),
        ),
        (
            NTA,
            "nta_2025_release.html",
            ResultDeclared(exam="JEE Main", year=2025),
            ResultDeclared(exam="JEE Main", year=2025, session=1),
        ),
    ],
)
def test_historical_replay(url, filename, rule, wrong):
    body = (FIXTURES / filename).read_bytes()
    initial = (
        (FIXTURES / "cbse_scheduled.html").read_bytes()
        if url == CBSE
        else notice("Examination calendar")
    )
    for selected, expected in [(rule, 1), (wrong, 0), (AdmissionOpen(), 0)]:
        step = run_board(url, selected)
        assert not step(0, initial).events
        assert step(1, b"<main>Results declared</main>").skipped == "parse"
        decision = step(2, body)
        assert decision.skipped is None
        assert len(decision.events) == expected
        # Changing only the layout must not alert again.
        changed = (
            body.replace(b"<ol>", b"<ul>")
            .replace(b"</ol>", b"</ul>")
            .replace(b"<h4>", b"<h2>")
            .replace(b"</h4>", b"</h2>")
        )
        again = step(3, changed)
        assert again.skipped is None and not again.events


@pytest.mark.parametrize(
    "heading",
    [
        "NTA declares staff recruitment results",
        "JEE Main mock test results declared",
        "Class X quiz results published",
        "Notification of result declaration Class XII expected tomorrow",
        "Declaration of the Result/NTA Scores for the Joint Entrance Examination scheduled next week",
    ],
)
def test_unrelated_or_unconfirmed_publication(heading):
    assert classify(heading) != "declared"


def test_ambiguous_layout_preserves_the_last_known_release():
    body = (FIXTURES / "cbse_2026_release.html").read_bytes()
    step = run_board(CBSE)
    assert not step(0, body).events
    assert step(1, body.replace(b"</ol>", b"</ol><ul></ul>")).skipped == "parse"
    assert (
        step(2, body.replace(b"</li>", b'<a href="/other.pdf">Other</a></li>')).skipped
        == "parse"
    )
    assert not step(3, body).events
