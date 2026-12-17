from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema


@pytest.fixture
async def client(migrated, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app import auth
    from app.database import get_db
    from app.main import app
    from app.security.passwords import AttemptLimiter

    def isolated_db():
        with Session(migrated[0], join_transaction_mode="create_savepoint") as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated_db)
    monkeypatch.setattr(auth, "_attempts", AttemptLimiter())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as api:
        yield api


@pytest.fixture
def migrated():
    from app.database import engine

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


@pytest.fixture
def db(migrated):
    with Session(migrated[0], join_transaction_mode="create_savepoint") as session:
        yield session


@pytest.fixture
def isolated():
    from app.database import engine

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
    from app.models import Source, User, Watch, WatchSource

    with Session(isolated) as db, db.begin():
        source = Source(
            canonical_url="https://campus.example/notices",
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
