from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.demo import demo_checks
from app.evaluator.conditions import (
    KeywordAppears,
    NumericThreshold,
    Stock,
    TextChanged,
)
from app.monitor import Event
from app.notifications import mailpit
from app.notifications.templates import render
from app.schemas.observation import Item


@pytest.fixture
def event():
    (match,) = [e for _, decision in demo_checks() for e in decision.events]
    return Event.model_validate(match.model_dump(mode="json"))


def test_local_multipart_message(event, monkeypatch):
    smtp = MagicMock()
    monkeypatch.setattr(mailpit, "SMTP", smtp)
    message_id = mailpit.send_test(event)
    smtp.assert_called_once_with("127.0.0.1", 1025, timeout=5)
    sent = smtp.return_value.__enter__.return_value.send_message
    sent.assert_called_once()
    message = sent.call_args.args[0]
    assert message["Message-ID"] == message_id
    assert message["To"] == "preview@example.test"
    assert message["Subject"] == "Internet Watchdog | Found “Results declared”"
    assert message.get_content_type() == "multipart/alternative"
    for subtype in ("plain", "html"):
        body = message.get_body((subtype,)).get_content()
        assert "2026-12-16 09:03:00 UTC" in body
        assert "Results declared for the winter session." in body
        assert "Applications open today शुल्क ₹500" in body
        assert str(event.source_url) in body
        assert str(event.watch_id) not in body


def test_escaped_source_text_and_single_line_subject(event):
    rule = KeywordAppears(keyword="News\r\nBcc: bad@example.test")
    item = Item(text='<img src="bad"> News Bcc: bad@example.test')
    alert = render(event.model_copy(update={"condition": rule, "after": item}))
    assert "\n" not in alert.subject and "\r" not in alert.subject
    assert "<img" not in alert.html and "&lt;img" in alert.html
    assert '<img src="bad">' in alert.text


def test_long_unicode_page_shows_keyword_in_context(event):
    item = Item(text="ß" * 1000 + " RESULTS DECLARED today " + "x" * 2000)
    alert = render(event.model_copy(update={"after": item}))
    assert "RESULTS DECLARED today" in alert.text
    assert len(alert.text) < 800


def test_text_change_shows_both_excerpts(event):
    prefix = "A" * 1500
    alert = render(
        event.model_copy(
            update={
                "condition": TextChanged(),
                "before": Item(text=prefix + " Monday"),
                "after": Item(text=prefix + " Tuesday"),
            }
        )
    )
    assert (
        "Monday" in alert.text and "Tuesday" in alert.text and prefix not in alert.text
    )


@pytest.mark.parametrize(
    "condition, item, headline, evidence",
    [
        (
            NumericThreshold(
                operator="lte", threshold=500, currency="INR", require_in_stock=True
            ),
            Item(value="499.90", currency="INR", in_stock=True),
            "at or below INR 500 and in stock",
            "INR 499.90 · In stock",
        ),
        (Stock(in_stock=False), Item(in_stock=False), "Out of stock", "Out of stock"),
    ],
)
def test_initial_match(event, condition, item, headline, evidence):
    alert = render(
        event.model_copy(
            update={
                "condition": condition,
                "before": None,
                "previous_at": None,
                "after": item,
                "observed_at": datetime.fromisoformat("2026-12-16T14:33:00+05:30"),
            }
        )
    )
    assert headline in alert.subject
    assert evidence in alert.text and evidence in alert.html
    assert "2026-12-16 09:03:00 UTC" in alert.text
    assert "Before" not in alert.text


def test_unavailable_mailpit_fails_clearly(monkeypatch, capsys):
    monkeypatch.setattr(
        mailpit, "SMTP", MagicMock(side_effect=ConnectionRefusedError())
    )
    with pytest.raises(SystemExit, match="Local delivery failed"):
        mailpit.main()
    assert "accepted" not in capsys.readouterr().out
