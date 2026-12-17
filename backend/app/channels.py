"""Signed-in channel linking. Destinations come only from trusted account data or the bot."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool
from sqlalchemy import delete, select, update

from app.auth import CurrentUser
from app.database import Database, settings
from app.models import ChannelChallenge, NotificationChannel, NotificationOutbox
from app.notifications import linking, smtp, telegram
from app.security.passwords import AttemptLimiter

router = APIRouter(prefix="/channels", tags=["channels"])
_attempts = AttemptLimiter()


class LinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel_type: Literal["telegram", "email"]


class Confirmation(LinkRequest):
    code: SecretStr = Field(max_length=128)


class Channel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    channel_type: str
    destination: str
    enabled: bool
    verified_at: datetime | None


@router.get("")
def channels(user: CurrentUser, db: Database) -> list[Channel]:
    return [
        Channel.model_validate(row)
        for row in db.scalars(
            select(NotificationChannel)
            .where(NotificationChannel.user_id == user.id)
            .order_by(NotificationChannel.id)
        )
    ]


@router.get("/availability")
def availability(user: CurrentUser) -> dict[str, bool]:
    """Report configured transports without exposing provider settings."""
    return {
        "email": smtp.configured(settings),
        "telegram": telegram.configured(settings),
    }


@router.post("", status_code=202)
def start_link(request: LinkRequest, user: CurrentUser, db: Database):
    kind = request.channel_type
    provider = telegram if kind == "telegram" else smtp
    if not provider.configured(settings):
        raise HTTPException(503, "Channel is not configured")
    if not _attempts.allow(f"start:{user.id}:{kind}", 3):
        raise HTTPException(
            429, "Too many link requests", headers={"Retry-After": "60"}
        )
    user_id, email = user.id, user.email
    token = linking.begin(db, user_id, kind, email)
    db.commit()
    url = None
    if kind == "telegram":
        url = f"https://t.me/{settings.telegram_bot_username}?start={token}"
    else:
        try:
            smtp.send_code(settings, email, token)
        except (OSError, ValueError):
            db.execute(
                delete(ChannelChallenge).where(
                    ChannelChallenge.user_id == user_id,
                    ChannelChallenge.channel_type == kind,
                    ChannelChallenge.code_hash == linking.digest(token),
                )
            )
            db.commit()
            raise HTTPException(502, "Unable to send verification email") from None
    return {"start_url": url, "expires_in": int(linking.LIFETIME.total_seconds())}


@router.post("/verify")
def verify(request: Confirmation, user: CurrentUser, db: Database) -> Channel:
    if not _attempts.allow(f"verify:{user.id}", 10):
        raise HTTPException(
            429, "Too many verification attempts", headers={"Retry-After": "60"}
        )
    channel = linking.confirm(
        db, user.id, request.channel_type, request.code.get_secret_value()
    )
    if channel is None:
        raise HTTPException(400, "Invalid or expired verification code")
    result = Channel.model_validate(channel)
    db.commit()
    return result


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


@router.patch("/{channel_id}")
def set_preference(
    channel_id: UUID, request: Preference, user: CurrentUser, db: Database
) -> Channel:
    channel = db.scalar(
        select(NotificationChannel)
        .where(
            NotificationChannel.id == channel_id, NotificationChannel.user_id == user.id
        )
        .with_for_update()
    )
    if channel is None:
        raise HTTPException(404, "Channel not found")
    if request.enabled and channel.verified_at is None:
        raise HTTPException(409, "Verify this channel before enabling it")
    channel.enabled = request.enabled
    if not request.enabled:
        db.execute(
            update(NotificationOutbox)
            .where(
                NotificationOutbox.user_id == user.id,
                NotificationOutbox.channel_id == channel_id,
                NotificationOutbox.status.in_(("pending", "sending")),
            )
            .values(status="failed")
        )
    result = Channel.model_validate(channel)
    db.commit()
    return result


@router.delete("/{channel_id}", status_code=204)
def unlink(channel_id: UUID, user: CurrentUser, db: Database) -> None:
    owned = (
        NotificationChannel.id == channel_id,
        NotificationChannel.user_id == user.id,
    )
    # Match confirmation's lock order to avoid deadlock during concurrent relinking.
    kind = select(NotificationChannel.channel_type).where(*owned).scalar_subquery()
    db.execute(
        delete(ChannelChallenge)
        .where(
            ChannelChallenge.user_id == user.id,
            ChannelChallenge.channel_type == kind,
        )
        .execution_options(synchronize_session=False)
    )
    if (
        db.scalar(
            delete(NotificationChannel).where(*owned).returning(NotificationChannel.id)
        )
        is None
    ):
        raise HTTPException(404, "Channel not found")
    db.commit()
