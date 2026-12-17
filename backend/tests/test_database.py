"""Run real migrations in a transaction-local schema, never against public tables."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import engine
from app.models import (
    Base,
    EventRecord,
    Job,
    NotificationChannel,
    NotificationOutbox,
    ObservationRecord,
    Source,
    User,
    Watch,
    WatchSource,
    WatchState,
)


@pytest.fixture
def migrated():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with engine.connect() as connection:
        schema = f"test_{uuid4().hex}"
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        connection.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
        assert (
            connection.exec_driver_sql("SELECT current_schema()").scalar_one() == schema
        )
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        yield connection, config, schema
        # Closing the outer transaction rolls back the entire temporary schema.


def test_migration_round_trip(migrated):
    connection, config, schema = migrated
    expected = set(Base.metadata.tables) | {"alembic_version"}
    assert set(inspect(connection).get_table_names(schema=schema)) == expected
    command.downgrade(config, "base")
    assert inspect(connection).get_table_names(schema=schema) == ["alembic_version"]
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    assert set(inspect(connection).get_table_names(schema=schema)) == expected


@pytest.fixture
def db(migrated):
    with Session(migrated[0], join_transaction_mode="create_savepoint") as session:
        yield session


def save(db, row):
    db.add(row)
    db.flush()
    return row


def reject(db, row, sqlstate):
    with pytest.raises(IntegrityError) as exc, db.begin_nested():
        save(db, row)
    assert exc.value.orig.sqlstate == sqlstate


def test_users_and_source_defaults(db):
    user = save(db, User(email="User@example.org", password_hash="test"))
    assert user.id and user.created_at.tzinfo
    reject(db, User(email="user@example.org", password_hash="other"), "23505")
    reject(
        db,
        Watch(user_id=user.id, interval_seconds=0, condition_json={"kind": "stock"}),
        "23514",
    )
    reject(
        db,
        NotificationChannel(
            user_id=user.id, channel_type="email", destination=user.email, enabled=True
        ),
        "23514",
    )
    source = save(
        db,
        Source(
            canonical_url="https://example.org/",
            adapter="html",
            access_policy={},
            minimum_interval_seconds=60,
        ),
    )
    assert not source.enabled
    job = save(db, Job(source_id=source.id, next_run_at=datetime.now(UTC)))
    assert job.status == "pending" and job.attempts == 0


def test_watch_state_and_delivery_integrity(db):
    owner, other = [
        save(db, User(email=f"{i}@example.org", password_hash="test")) for i in range(2)
    ]
    first, second = [
        save(
            db,
            Source(
                canonical_url=f"https://example.org/{i}",
                adapter="html",
                access_policy={},
                minimum_interval_seconds=60,
            ),
        )
        for i in range(2)
    ]
    watch = save(
        db,
        Watch(
            user_id=owner.id,
            condition_json={"kind": "text_changed"},
            interval_seconds=300,
        ),
    )
    save(db, WatchSource(watch_id=watch.id, source_id=first.id))
    pair = dict(watch_id=watch.id, source_id=first.id)
    observation = save(
        db,
        ObservationRecord(
            source_id=second.id,
            fetched_at=datetime.now(UTC),
            status="error",
            error_reason="fetch",
        ),
    )
    reject(
        db, WatchState(**pair, last_processed_observation_id=observation.id), "23503"
    )
    save(db, WatchState(**pair, baseline={"items": []}))
    fields = dict(**pair, evidence={"change": "example"}, dedupe_key=uuid4())
    reject(db, EventRecord(**fields, user_id=other.id), "23503")
    event = save(db, EventRecord(**fields, user_id=owner.id))
    reject(db, EventRecord(**fields, user_id=owner.id), "23505")
    mine, theirs = [
        save(
            db,
            NotificationChannel(
                user_id=u.id, channel_type="email", destination=u.email
            ),
        )
        for u in (owner, other)
    ]
    delivery = dict(event_id=event.id, user_id=owner.id)
    reject(db, NotificationOutbox(**delivery, channel_id=theirs.id), "23503")
    save(db, NotificationOutbox(**delivery, channel_id=mine.id))
    reject(db, NotificationOutbox(**delivery, channel_id=mine.id), "23505")
    db.delete(owner)
    db.flush()
    for table in (Watch, WatchState, EventRecord, NotificationOutbox):
        assert db.scalar(select(table)) is None
    assert db.scalar(select(User)) == other
