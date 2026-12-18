from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

from .config import Settings

settings = Settings()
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
    pool_timeout=3,
    connect_args={"connect_timeout": 3},
)


def get_db() -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as db:
        yield db


Database = Annotated[Session, Depends(get_db)]
