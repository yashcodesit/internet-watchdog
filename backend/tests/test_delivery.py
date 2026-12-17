from datetime import UTC, datetime, timedelta
from smtplib import SMTPDataError
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.channels import Preference, set_preference
from app.database import settings
from app.models import NotificationChannel, NotificationOutbox, User, Watch
from app.notifications import delivery, smtp, telegram
from app.persistence import process_check
from app.schemas.observation import Item, Observation


@pytest.fixture
def config():
    return settings.model_copy(
        update=dict(
            telegram_bot_username="TestBot",
            telegram_bot_token=SecretStr("123:dummy"),
            smtp_host="smtp.example.org",
            smtp_from="alerts@example.org",
            smtp_username="dummy",
            smtp_password=SecretStr("dummy"),
        )
    )


@pytest.fixture
def queued(isolated, watches):
    source, first, second = watches
    with Session(isolated) as db, db.begin():
        for watch, email in (
            (first, "first@example.org"),
            (second, "other@example.org"),
        ):
            db.add(
                NotificationChannel(
                    user_id=db.get(Watch, watch).user_id,
                    channel_type="email",
                    destination=email,
                    verified_at=func.now(),
                    enabled=True,
                )
            )
        for index, text in enumerate(("Closed", "Open for registration")):
            process_check(
                db,
                first,
                Observation(
                    source_id=source,
                    source_url="https://campus.example/notices",
                    fetched_at=datetime(2026, 12, 17, 9, index, tzinfo=UTC),
                    items=(Item(text=text),),
                ),
            )
        return db.scalars(select(NotificationOutbox.id)).one()


def test_retry_then_sent_only_to_owner(isolated, queued, config, monkeypatch):
    messages = []

    def send(_, message):
        messages.append(message)
        assert not delivery.run_once(isolated, config)
        if len(messages) == 1:
            raise SMTPDataError(451, b"busy")

    monkeypatch.setattr(smtp, "send", send)
    assert delivery.run_once(isolated, config)
    assert not delivery.run_once(isolated, config)
    with Session(isolated) as db, db.begin():
        row = db.get(NotificationOutbox, queued)
        assert row.status == "pending" and row.attempts == 1
        assert row.next_attempt_at > db.scalar(select(func.now())) + timedelta(
            seconds=20
        )
        row.next_attempt_at = func.now()
    assert delivery.run_once(isolated, config)
    assert not delivery.run_once(isolated, config)
    assert len(messages) == 2
    assert messages[0]["Message-ID"] == messages[1]["Message-ID"]
    assert all(m["To"] == "first@example.org" for m in messages)
    with Session(isolated) as db:
        assert db.get(NotificationOutbox, queued).status == "sent"


def test_lost_claim_and_opt_out(isolated, queued, config, monkeypatch):
    with Session(isolated) as db, db.begin():
        first = delivery.claim(db, ["email"])
    with Session(isolated) as db, db.begin():
        db.get(NotificationOutbox, queued).next_attempt_at = func.now()
    with Session(isolated) as db, db.begin():
        second = delivery.claim(db, ["email"])
    with Session(isolated) as db:
        delivery.finish(db, first, "sent")
        row = db.get(NotificationOutbox, queued)
        assert row.status == "sending" and row.attempts == 2
        user = db.get(User, row.user_id)
        set_preference(row.channel_id, Preference(enabled=False), user, db)
        assert delivery._load(db, second) is None
        set_preference(row.channel_id, Preference(enabled=True), user, db)
        delivery.finish(db, second, "pending")
        db.commit()
    send = MagicMock()
    monkeypatch.setattr(smtp, "send", send)
    assert not delivery.run_once(isolated, config)
    send.assert_not_called()


@pytest.mark.parametrize("status,attempts", [(550, 0), (450, 4)])
def test_permanent_or_exhausted(
    isolated, queued, config, monkeypatch, status, attempts
):
    with Session(isolated) as db, db.begin():
        db.get(NotificationOutbox, queued).attempts = attempts
    monkeypatch.setattr(
        smtp, "send", MagicMock(side_effect=SMTPDataError(status, b"failure"))
    )
    assert delivery.run_once(isolated, config)
    with Session(isolated) as db:
        assert db.get(NotificationOutbox, queued).status == "failed"


def test_telegram_wait_and_unconfigured_provider(isolated, queued, config, monkeypatch):
    with Session(isolated) as db, db.begin():
        channel = db.get(
            NotificationChannel, db.get(NotificationOutbox, queued).channel_id
        )
        channel.channel_type = "telegram"
        channel.destination = "1234"
    assert not delivery.run_once(
        isolated, config.model_copy(update={"telegram_bot_token": None})
    )
    connection = MagicMock()
    response = connection.return_value.getresponse.return_value
    response.status = 429
    response.read.return_value = b'{"parameters":{"retry_after":360}}'
    monkeypatch.setattr(telegram, "HTTPSConnection", connection)
    assert delivery.run_once(isolated, config)
    with Session(isolated) as db, db.begin():
        row = db.get(NotificationOutbox, queued)
        assert row.attempts == 1 and row.status == "pending"
        assert row.next_attempt_at > db.scalar(select(func.now())) + timedelta(
            seconds=340
        )
        row.next_attempt_at = func.now()
    call = MagicMock()
    monkeypatch.setattr(telegram, "call", call)
    assert delivery.run_once(isolated, config)
    assert call.call_args.args[1] == "sendMessage"
    assert call.call_args.kwargs["chat_id"] == 1234
    assert "Open for registration" in call.call_args.kwargs["text"]
    assert not delivery.run_once(isolated, config)
