"""Exercise durable state with committed transactions and fresh connections."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.database import engine
from app.models import (
    EventRecord,
    ObservationRecord,
    Source,
    User,
    Watch,
    WatchSource,
    WatchState,
)
from app.persistence import process_check
from app.schemas.observation import FailedCheck, Item, Observation

URL = "https://campus.example/notices"


@pytest.fixture
def isolated():
    # Restrict search_path to this test schema, including after reconnecting.
    schema = f"restart_{uuid4().hex}"
    test_engine = create_engine(
        engine.url,
        poolclass=NullPool,
        connect_args={"options": f"-csearch_path={schema}"},
    )
    with engine.begin() as conn:
        conn.execute(CreateSchema(schema))
    try:
        with test_engine.begin() as conn:
            assert conn.scalar(select(func.current_schema())) == schema
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        yield test_engine
    finally:
        test_engine.dispose()
        with engine.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))


@pytest.fixture
def watches(isolated):
    with Session(isolated) as db, db.begin():
        source = Source(
            canonical_url=URL,
            adapter="html",
            enabled=True,
            access_policy={"reviewed": True},
            minimum_interval_seconds=60,
        )
        db.add(source)
        ids = []
        for index in range(2):
            user = User(email=f"user{index}@example.org", password_hash="test")
            db.add(user)
            db.flush()
            watch = Watch(
                user_id=user.id,
                interval_seconds=60,
                condition_json={"kind": "keyword_appears", "keyword": "open"},
                alert_policy={"rearm": index == 0},
            )
            db.add(watch)
            db.flush()
            db.add(WatchSource(watch_id=watch.id, source_id=source.id))
            ids.append(watch.id)
        return source.id, *ids


def sample(source_id, minute, text):
    fields = dict(
        source_id=source_id,
        source_url=URL,
        fetched_at=datetime(2026, 12, 17, tzinfo=UTC) + timedelta(minutes=minute),
    )
    if text is None:
        return FailedCheck(**fields, reason="fetch")
    return Observation(**fields, items=(Item(text=text),))


def apply(isolated, watch_id, check):
    with Session(isolated) as db, db.begin():
        return process_check(db, watch_id, check)


def test_reconnect_rollback_replay_and_failure(isolated, watches):
    source_id, watch_id, _ = watches
    initial = sample(source_id, 0, "Pending")
    change = sample(source_id, 2, "Open")
    assert not apply(isolated, watch_id, initial).events
    assert apply(isolated, watch_id, sample(source_id, 1, None)).skipped == "fetch"
    with pytest.raises(RuntimeError, match="interrupted"):
        with Session(isolated) as db, db.begin():
            assert process_check(db, watch_id, change).events
            raise RuntimeError("interrupted")
    with Session(isolated) as db:
        assert db.scalar(select(EventRecord)) is None
        assert db.scalar(select(func.count()).select_from(ObservationRecord)) == 2
        failure = db.scalar(
            select(ObservationRecord).where(ObservationRecord.status == "error")
        )
        assert failure.normalized_data is None and failure.error_reason == "fetch"
    (event,) = apply(isolated, watch_id, change).events
    assert event.previous_at == initial.fetched_at
    assert event.before == initial.items[0]
    assert apply(isolated, watch_id, change).skipped == "stale"
    assert apply(isolated, watch_id, initial).skipped == "stale"
    assert not apply(isolated, watch_id, sample(source_id, 3, "Open")).events
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(ObservationRecord)) == 4
        assert db.scalars(select(EventRecord)).one().evidence == event.model_dump(
            mode="json"
        )


def test_fresh_process_observes_saved_baseline(isolated, watches):
    source_id, watch_id, _ = watches
    apply(isolated, watch_id, sample(source_id, 0, "Pending"))
    with isolated.connect() as conn:
        schema = conn.scalar(select(func.current_schema()))
    worker = """
import sys
from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.database import engine
from app.persistence import process_check
from app.schemas.observation import Observation

with Session(engine) as db, db.begin():
    assert db.scalar(select(func.current_schema())) == sys.argv[1]
    result = process_check(db, UUID(sys.argv[2]), Observation.model_validate_json(sys.argv[3]))
    assert result.events[0].before.text == "Pending"
"""
    changed = sample(source_id, 1, "Open")
    subprocess.run(
        [
            sys.executable,
            "-c",
            worker,
            schema,
            str(watch_id),
            changed.model_dump_json(),
        ],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PGOPTIONS": f"-csearch_path={schema}"},
        check=True,
        timeout=45,
    )
    assert apply(isolated, watch_id, changed).skipped == "stale"
    with Session(isolated) as db:
        assert db.scalars(select(EventRecord)).one().watch_id == watch_id


def test_concurrent_delivery_of_same_check(isolated, watches):
    source_id, watch_id, _ = watches
    apply(isolated, watch_id, sample(source_id, 0, "Pending"))
    changed = sample(source_id, 1, "Open")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: apply(isolated, watch_id, changed), range(2)))
    assert sorted(len(result.events) for result in results) == [0, 1]
    assert sum(result.skipped == "stale" for result in results) == 1


def test_shared_observation_and_independent_rearm(isolated, watches):
    source_id, first, second = watches
    for minute, text in enumerate(("Pending", "Open", "Pending", "Open")):
        check = sample(source_id, minute, text)
        for watch_id in (first, second):
            apply(isolated, watch_id, check)
    with Session(isolated) as db:
        assert db.scalar(select(func.count()).select_from(ObservationRecord)) == 4
        assert db.scalar(select(func.count()).select_from(WatchState)) == 2
        assert dict(
            db.execute(
                select(EventRecord.watch_id, func.count()).group_by(
                    EventRecord.watch_id
                )
            ).all()
        ) == {first: 2, second: 1}


def test_paused_revoked_unlinked_and_conflicting_checks(isolated, watches):
    source_id, first, second = watches
    check = sample(source_id, 0, "Pending")
    with pytest.raises(ValueError, match="not linked"):
        apply(isolated, first, sample(uuid4(), 0, "Wrong source"))
    apply(isolated, first, check)
    with pytest.raises(ValueError, match="Conflicting"):
        apply(isolated, second, sample(source_id, 0, "Different"))
    with Session(isolated) as db, db.begin():
        db.get(Watch, first).status = "paused"
        db.get(Source, source_id).enabled = False
    assert apply(isolated, first, check).skipped == "paused"
    assert apply(isolated, second, check).skipped == "blocked"
