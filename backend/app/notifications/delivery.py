"""Deliver one verified event/channel pair at a time, outside database transactions."""

import argparse
import logging
import random
import time
from dataclasses import dataclass
from datetime import timedelta
from smtplib import SMTPRecipientsRefused, SMTPResponseException
from uuid import UUID

from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EventRecord, NotificationChannel, NotificationOutbox
from app.monitor import Event
from app.notifications import smtp, telegram
from app.notifications.templates import render

MAX_ATTEMPTS = 5
LEASE = timedelta(minutes=3)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claim:
    id: UUID
    attempt: int


def providers(config: Settings) -> list[str]:
    return [
        name
        for name, provider in (("email", smtp), ("telegram", telegram))
        if provider.configured(config)
    ]


def claim(db: Session, kinds: list[str]) -> Claim | None:
    row = db.scalar(
        select(NotificationOutbox)
        .join(NotificationChannel)
        .where(
            NotificationOutbox.status.in_(("pending", "sending")),
            NotificationOutbox.next_attempt_at <= func.statement_timestamp(),
            NotificationChannel.channel_type.in_(kinds),
            NotificationChannel.enabled,
            NotificationChannel.verified_at.is_not(None),
        )
        .order_by(NotificationOutbox.next_attempt_at, NotificationOutbox.id)
        .limit(1)
        .with_for_update(of=NotificationOutbox, skip_locked=True)
    )
    if row is None:
        return None
    if row.attempts >= MAX_ATTEMPTS:
        row.status = "failed"
        return None
    row.attempts += 1
    row.status = "sending"
    row.next_attempt_at = db.scalar(select(func.clock_timestamp())) + LEASE
    return Claim(row.id, row.attempts)


def _current(ticket: Claim):
    return (
        NotificationOutbox.id == ticket.id,
        NotificationOutbox.status == "sending",
        NotificationOutbox.attempts == ticket.attempt,
    )


def _load(db: Session, ticket: Claim):
    # Composite foreign keys include user_id in both joins.
    return db.execute(
        select(
            NotificationChannel.channel_type,
            NotificationChannel.destination,
            EventRecord.evidence,
            EventRecord.watch_id,
            EventRecord.source_id,
            EventRecord.dedupe_key,
        )
        .select_from(NotificationOutbox)
        .join_from(NotificationOutbox, NotificationChannel)
        .join_from(NotificationOutbox, EventRecord)
        .where(
            *_current(ticket),
            NotificationOutbox.next_attempt_at > func.clock_timestamp(),
            NotificationChannel.enabled,
            NotificationChannel.verified_at.is_not(None),
        )
    ).one_or_none()


def finish(db: Session, ticket: Claim, status: str, retry_after: int = 0) -> None:
    values = {"status": status}
    if status == "pending":
        if ticket.attempt >= MAX_ATTEMPTS:
            values["status"] = "failed"
        else:
            delay = 30 * 2 ** (ticket.attempt - 1) * random.uniform(1, 1.25)
            values["next_attempt_at"] = db.scalar(
                select(func.clock_timestamp())
            ) + timedelta(seconds=max(delay, retry_after))
    # A replacement worker or a channel opt-out invalidates this attempt.
    db.execute(update(NotificationOutbox).where(*_current(ticket)).values(**values))


def _send(config: Settings, ticket: Claim, row) -> None:
    event = Event.model_validate(row.evidence)
    if (event.watch_id, event.source_id, event.dedupe_key) != (
        row.watch_id,
        row.source_id,
        row.dedupe_key,
    ):
        raise ValueError("Inconsistent event evidence")
    alert = render(event)
    if row.channel_type == "email":
        domain = config.smtp_from.rsplit("@", 1)[1]
        message = smtp.alert_message(row.destination, alert, f"<{ticket.id}@{domain}>")
        smtp.send(config, message)
    elif (
        row.channel_type == "telegram"
        and row.destination.isdecimal()
        and int(row.destination) > 0
    ):
        text = alert.text
        if len(text) > 4096:
            suffix = f"…\n\nSource\n{event.source_url}"
            text = text[: 4096 - len(suffix)] + suffix
        telegram.call(
            config,
            "sendMessage",
            chat_id=int(row.destination),
            text=text,
            link_preview_options={"is_disabled": True},
        )
    else:
        raise ValueError("Invalid channel")


def run_once(engine: Engine, config: Settings) -> bool:
    with Session(engine) as db, db.begin():
        ticket = claim(db, providers(config))
    if ticket is None:
        return False
    with Session(engine) as db:
        row = _load(db, ticket)
    if row is None:
        return True
    status, retry_after = "sent", 0
    try:
        _send(config, ticket, row)
    except telegram.BotError as exc:
        status = (
            "pending"
            if exc.status is None or exc.status in (408, 429) or exc.status >= 500
            else "failed"
        )
        retry_after = exc.retry_after
    except SMTPRecipientsRefused as exc:
        status = (
            "pending"
            if any(400 <= code < 500 for code, _ in exc.recipients.values())
            else "failed"
        )
    except SMTPResponseException as exc:
        status = "pending" if 400 <= exc.smtp_code < 500 else "failed"
    except OSError:
        status = "pending"
    except ValueError:
        status = "failed"
    with Session(engine) as db, db.begin():
        finish(db, ticket, status, retry_after)
    return True


def main() -> None:
    from app.database import engine, settings

    parser = argparse.ArgumentParser(description="Deliver queued notifications")
    parser.add_argument(
        "--once", action="store_true", help="Poll for one delivery and exit"
    )
    args = parser.parse_args()
    if not providers(settings):
        raise SystemExit("Configure Telegram or SMTP before starting delivery.")
    try:
        while True:
            try:
                worked = run_once(engine, settings)
            except Exception as exc:
                logger.error("Delivery worker error (%s)", type(exc).__name__)
                if args.once:
                    raise SystemExit(1) from None
                worked = False
            if args.once:
                return
            if not worked:
                time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
