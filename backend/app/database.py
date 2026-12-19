from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from .config import Settings

settings = Settings()
pool = {"poolclass": NullPool} if settings.postgres_cloud else {"pool_timeout": 3}
connection = {"connect_timeout": 5}
if settings.postgres_cloud:
    from pathlib import Path

    connection.update(
        sslmode="verify-full",
        sslrootcert=str(Path(__file__).with_name("prod-ca-2021.crt")),
        prepare_threshold=None,
    )

engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    ),
    pool_pre_ping=True,
    connect_args=connection,
    **pool,
)


def get_db() -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as db:
        yield db


Database = Annotated[Session, Depends(get_db)]
