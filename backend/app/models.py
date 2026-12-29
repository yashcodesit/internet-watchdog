"""PostgreSQL storage for public sources and user-owned watches."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict: JSONB(none_as_null=True),
    }


Id = Annotated[
    UUID, mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
]
Created = Annotated[datetime, mapped_column(server_default=func.now())]
Owner = Annotated[
    UUID, mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
]


class User(Base):
    __tablename__ = "users"
    id: Mapped[Id]
    email: Mapped[str] = mapped_column()
    password_hash: Mapped[str]
    recent_searches: Mapped[list] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), deferred=True
    )
    created_at: Mapped[Created]
    __table_args__ = (Index("uq_users_email_lower", func.lower(email), unique=True),)


class LoginSession(Base):
    __tablename__ = "sessions"
    id: Mapped[Id]
    user_id: Mapped[Owner]
    token_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[Created]
    expires_at: Mapped[datetime] = mapped_column(index=True)
    __table_args__ = (CheckConstraint("expires_at > created_at", name="valid_expiry"),)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[Id]
    canonical_url: Mapped[str] = mapped_column(unique=True)
    adapter: Mapped[str]
    access_policy: Mapped[dict]
    minimum_interval_seconds: Mapped[int]
    enabled: Mapped[bool] = mapped_column(server_default=text("false"))

    @property
    def custom(self) -> bool:
        return (
            isinstance(self.access_policy, dict)
            and self.access_policy.get("custom_website") is True
        )

    @property
    def permitted(self) -> bool:
        policy = self.access_policy
        return bool(
            self.enabled
            and isinstance(policy, dict)
            and not policy.get("private")
            and (
                policy.get("authorized") is True and self.adapter == "html"
                if self.custom
                else policy.get("reviewed") is True
            )
        )

    __table_args__ = (
        CheckConstraint("minimum_interval_seconds > 0", name="positive_min_interval"),
        CheckConstraint("canonical_url LIKE 'https://%'", name="https_source"),
    )


class Watch(Base):
    __tablename__ = "watches"
    id: Mapped[Id]
    user_id: Mapped[Owner]
    condition_json: Mapped[dict]
    interval_seconds: Mapped[int]
    status: Mapped[str] = mapped_column(server_default="active")
    alert_policy: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    created_at: Mapped[Created]
    __table_args__ = (
        UniqueConstraint("id", "user_id"),
        CheckConstraint("interval_seconds > 0", name="positive_watch_interval"),
        CheckConstraint("status IN ('active','paused')", name="watch_status"),
        CheckConstraint(
            "jsonb_typeof(condition_json) = 'object' AND condition_json ? 'kind'",
            name="condition_kind",
        ),
    )


class PriceSeries(Base):
    __tablename__ = "price_series"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    listing: Mapped[str] = mapped_column(primary_key=True)
    currency: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    store: Mapped[str]
    url: Mapped[str]
    direct: Mapped[bool]
    points: Mapped[list] = mapped_column(JSONB)
    updated_at: Mapped[datetime]


class WatchSource(Base):
    __tablename__ = "watch_sources"
    watch_id: Mapped[UUID] = mapped_column(
        ForeignKey("watches.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("sources.id"), primary_key=True, index=True
    )
    config: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))


class HostLimit(Base):
    __tablename__ = "host_limits"
    hostname: Mapped[str] = mapped_column(primary_key=True)
    next_allowed_at: Mapped[datetime]


class Job(Base):
    __tablename__ = "jobs"
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True
    )
    next_run_at: Mapped[datetime]
    last_started_at: Mapped[datetime | None]
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None]
    retry_until: Mapped[datetime | None]
    last_error: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(server_default="0")
    status: Mapped[str] = mapped_column(server_default="pending")
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="job_attempts"),
        CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_until IS NOT NULL AND last_started_at IS NOT NULL)"
            " OR (status <> 'running' AND lease_token IS NULL AND lease_until IS NULL)",
            name="job_lease",
        ),
        CheckConstraint(
            "status IN ('pending','running','failed','paused')", name="job_status"
        ),
        Index("ix_jobs_due", "status", "next_run_at"),
        Index(
            "ix_jobs_lease", "lease_until", postgresql_where=text("status = 'running'")
        ),
    )


class ObservationRecord(Base):
    __tablename__ = "observations"
    id: Mapped[Id]
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"))
    fetched_at: Mapped[datetime]
    normalized_data: Mapped[dict | None]
    content_hash: Mapped[str | None]
    status: Mapped[str]
    error_reason: Mapped[str | None]
    __table_args__ = (
        UniqueConstraint("id", "source_id"),
        Index("ix_observations_history", "source_id", "fetched_at"),
        CheckConstraint(
            "(status = 'ok' AND normalized_data IS NOT NULL AND content_hash IS NOT NULL AND error_reason IS NULL)"
            " OR (status = 'error' AND normalized_data IS NULL AND content_hash IS NULL AND error_reason IS NOT NULL)",
            name="observation_result",
        ),
    )


class WatchState(Base):
    __tablename__ = "watch_state"
    watch_id: Mapped[UUID] = mapped_column(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    last_match: Mapped[bool | None]
    baseline: Mapped[dict | None]
    latest_report: Mapped[dict | None]
    last_processed_observation_id: Mapped[UUID | None] = mapped_column(index=True)
    check_count: Mapped[int] = mapped_column(BigInteger, server_default="0")
    __table_args__ = (
        ForeignKeyConstraint(
            ["watch_id", "source_id"],
            ["watch_sources.watch_id", "watch_sources.source_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["last_processed_observation_id", "source_id"],
            ["observations.id", "observations.source_id"],
        ),
    )


class EventRecord(Base):
    __tablename__ = "events"
    id: Mapped[Id]
    watch_id: Mapped[UUID]
    source_id: Mapped[UUID]
    user_id: Mapped[UUID] = mapped_column(index=True)
    evidence: Mapped[dict]
    dedupe_key: Mapped[UUID] = mapped_column(unique=True)
    read_at: Mapped[datetime | None]
    created_at: Mapped[Created]
    __table_args__ = (
        ForeignKeyConstraint(
            ["watch_id", "source_id"],
            ["watch_sources.watch_id", "watch_sources.source_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["watch_id", "user_id"],
            ["watches.id", "watches.user_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "user_id"),
        Index("ix_events_history", "watch_id", "source_id", "created_at"),
        Index("ix_events_inbox", "user_id", "created_at", "id"),
    )


class ChannelChallenge(Base):
    __tablename__ = "channel_challenges"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    channel_type: Mapped[str] = mapped_column(primary_key=True)
    start_hash: Mapped[str | None] = mapped_column(unique=True)
    code_hash: Mapped[str | None]
    destination: Mapped[str | None]
    expires_at: Mapped[datetime]


class NotificationChannel(Base):
    __tablename__ = "notification_channels"
    id: Mapped[Id]
    user_id: Mapped[Owner]
    channel_type: Mapped[str]
    destination: Mapped[str]
    verified_at: Mapped[datetime | None]
    enabled: Mapped[bool] = mapped_column(server_default=text("false"))
    __table_args__ = (
        UniqueConstraint("id", "user_id"),
        UniqueConstraint("user_id", "channel_type", "destination"),
        CheckConstraint(
            "NOT enabled OR verified_at IS NOT NULL", name="channel_verified"
        ),
    )


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    id: Mapped[Id]
    user_id: Mapped[UUID]
    event_id: Mapped[UUID]
    channel_id: Mapped[UUID] = mapped_column(index=True)
    attempts: Mapped[int] = mapped_column(server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(server_default="pending")
    __table_args__ = (
        ForeignKeyConstraint(
            ["event_id", "user_id"], ["events.id", "events.user_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["channel_id", "user_id"],
            ["notification_channels.id", "notification_channels.user_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("event_id", "channel_id"),
        CheckConstraint("attempts >= 0", name="outbox_attempts"),
        CheckConstraint(
            "status IN ('pending','sending','sent','failed')", name="outbox_status"
        ),
        Index(
            "ix_outbox_due",
            "next_attempt_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )
