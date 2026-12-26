"""Opt-in restore drill. Only touches two random local Compose databases."""

import subprocess
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.database import engine, settings


def test_restore_linked_watch():
    assert settings.postgres_host in ("127.0.0.1", "localhost")
    assert not settings.postgres_cloud
    databases = []

    def postgres(program, *args, data=None):
        return subprocess.run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "db",
                program,
                "-U",
                settings.postgres_user,
                *args,
            ],
            input=data,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout

    def temporary_database():
        name = "release_test_" + uuid4().hex
        postgres("createdb", name)
        databases.append(name)
        return name

    def check(connection):
        return connection.execute(
            text("""
            select version_num, u.email, w.condition_json, w.interval_seconds,
                   s.canonical_url, ws.watch_id, ws.source_id
            from watch_sources ws join sources s on ws.source_id=s.id
            join watches w on w.id=ws.watch_id join users u on w.user_id=u.id
            cross join alembic_version
        """)
        ).one()

    source = target = None
    try:
        original = temporary_database()
        source = create_engine(engine.url.set(database=original))
        with source.begin() as db:
            config = Config("alembic.ini")
            config.attributes["connection"] = db
            command.upgrade(config, "head")
            db.exec_driver_sql("""
                insert into users(email,password_hash) values ('drill@example.org','disabled');
                insert into sources(canonical_url,adapter,access_policy,minimum_interval_seconds)
                  values ('https://example.org/notices','html','{}',900);
                insert into watches(user_id,condition_json,interval_seconds)
                  select id,'{"kind":"text_changed"}',900 from users;
                insert into watch_sources(watch_id,source_id)
                  select w.id,s.id from watches w cross join sources s;
            """)
            expected = check(db)
        archive = postgres("pg_dump", "-Fc", "--no-owner", original)
        restored = temporary_database()
        postgres(
            "pg_restore",
            "--single-transaction",
            "--no-owner",
            "--no-acl",
            "-d",
            restored,
            data=archive,
        )
        target = create_engine(engine.url.set(database=restored))
        with target.connect() as db:
            assert check(db) == expected
    finally:
        for database in (source, target):
            if database is not None:
                database.dispose()
        for name in databases:
            postgres("dropdb", name)
