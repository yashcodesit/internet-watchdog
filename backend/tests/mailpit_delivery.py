"""Opt-in integration test. Only the loopback Mailpit service receives mail."""

import time
from datetime import UTC, datetime, timedelta
from smtplib import SMTP
from uuid import uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import settings
from app.models import NotificationOutbox, User, Watch
from app.notifications import delivery, linking, smtp
from app.persistence import process_check
from app.schemas.observation import Item, Observation


def captured(address, subject):
    with httpx.Client(
        base_url="http://127.0.0.1:8025/api/v1/", trust_env=False, timeout=5
    ) as inbox:
        for _ in range(30):
            messages = inbox.get("messages").raise_for_status().json()["messages"]
            for summary in messages:
                if (
                    subject in summary["Subject"]
                    and summary["To"][0]["Address"] == address
                ):
                    return (
                        inbox.get("message/" + summary["ID"]).raise_for_status().json()
                    )
            time.sleep(0.1)
    raise AssertionError("Expected local message did not arrive")


def test_verified_inbox_receives_queued_change(isolated, watches, monkeypatch):
    address = f"watchdog-{uuid4().hex}@example.test"
    config = settings.model_copy(
        update=dict(
            smtp_host="127.0.0.1",
            smtp_port=1025,
            smtp_from="alerts@example.test",
            smtp_username="local",
            smtp_password=SecretStr("local"),
            telegram_bot_token=None,
        )
    )

    def local_send(_, message):
        assert message["To"] == address
        message["From"] = config.smtp_from
        with SMTP("127.0.0.1", 1025, timeout=5) as server:
            server.send_message(message)

    monkeypatch.setattr(smtp, "send", local_send)
    source, watch, _ = watches
    with Session(isolated) as db, db.begin():
        owner = db.get(Watch, watch).user_id
        db.get(User, owner).email = address
        code = linking.begin(db, owner, "email", address)
    smtp.send_code(config, address, code)
    proof = (
        captured(address, "Verify your Internet Watchdog email")["Text"]
        .strip()
        .splitlines()[-1]
    )
    url = "https://campus.example/notices"
    with Session(isolated) as db, db.begin():
        assert linking.confirm(db, owner, "email", proof).enabled
        for index, text in enumerate(("Registration closed", "Registration open")):
            process_check(
                db,
                watch,
                Observation(
                    source_id=source,
                    source_url=url,
                    fetched_at=datetime(2026, 12, 17, 10, tzinfo=UTC)
                    + timedelta(minutes=index),
                    items=(Item(text=text),),
                ),
            )
    assert delivery.run_once(isolated, config)
    assert not delivery.run_once(isolated, config)
    message = captured(address, "Found")
    for body in (message["Text"], message["HTML"]):
        for value in (
            url,
            "Registration closed",
            "Registration open",
            "2026-12-17 10:01:00 UTC",
        ):
            assert value in body
    with Session(isolated) as db:
        row = db.scalars(select(NotificationOutbox)).one()
        assert row.status == "sent" and row.attempts == 1
        assert message["MessageID"] == f"{row.id}@example.test"
