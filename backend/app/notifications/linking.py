"""Short-lived proofs of destination ownership. Commit before contacting providers."""

import hashlib
import secrets
from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import ChannelChallenge, NotificationChannel

LIFETIME = timedelta(minutes=10)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def begin(db: Session, user_id: UUID, kind: str, email: str) -> str:
    token = secrets.token_urlsafe(24)
    fields = dict(
        start_hash=digest(token) if kind == "telegram" else None,
        code_hash=digest(token) if kind == "email" else None,
        destination=email if kind == "email" else None,
        expires_at=func.clock_timestamp() + LIFETIME,
    )
    db.execute(
        insert(ChannelChallenge)
        .values(user_id=user_id, channel_type=kind, **fields)
        .on_conflict_do_update(index_elements=["user_id", "channel_type"], set_=fields)
    )
    return token


def accept_start(db: Session, token: str, chat_id: int) -> str | None:
    code = secrets.token_urlsafe(24)
    owner = db.scalar(
        update(ChannelChallenge)
        .where(
            ChannelChallenge.channel_type == "telegram",
            ChannelChallenge.start_hash == digest(token),
            ChannelChallenge.expires_at > func.clock_timestamp(),
        )
        .values(start_hash=None, code_hash=digest(code), destination=str(chat_id))
        .returning(ChannelChallenge.user_id)
    )
    return code if owner is not None else None


def confirm(
    db: Session, user_id: UUID, kind: str, code: str
) -> NotificationChannel | None:
    destination = db.scalar(
        delete(ChannelChallenge)
        .where(
            ChannelChallenge.user_id == user_id,
            ChannelChallenge.channel_type == kind,
            ChannelChallenge.code_hash == digest(code),
            ChannelChallenge.expires_at > func.clock_timestamp(),
        )
        .returning(ChannelChallenge.destination)
    )
    if destination is None:
        return None
    verified = dict(verified_at=func.clock_timestamp(), enabled=True)
    return db.scalar(
        insert(NotificationChannel)
        .values(user_id=user_id, channel_type=kind, destination=destination, **verified)
        .on_conflict_do_update(
            index_elements=["user_id", "channel_type", "destination"], set_=verified
        )
        .returning(NotificationChannel)
        .execution_options(populate_existing=True)
    )


def verification_text(code: str) -> str:
    return (
        "Enter this code in Internet Watchdog within 10 minutes of requesting the link. "
        "Do not share it. If you did not request a link, ignore this message.\n\n"
        + code
    )
