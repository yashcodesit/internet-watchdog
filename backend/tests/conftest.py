from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session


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
