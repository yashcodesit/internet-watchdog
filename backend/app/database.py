from sqlalchemy import URL, create_engine

from .config import Settings

settings = Settings()
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host="127.0.0.1",
        port=settings.postgres_port,
        database=settings.postgres_db,
    ),
    pool_pre_ping=True,
    pool_timeout=3,
    connect_args={"connect_timeout": 3},
)
