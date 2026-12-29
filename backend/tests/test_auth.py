from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app import auth
from app.database import get_db
from app.main import app
from app.models import LoginSession, User, Watch
from app.security import passwords

pytestmark = pytest.mark.anyio
HEADER = {"X-Watchdog-Request": "1"}
ACCOUNT = {"email": "Reader@example.org", "password": "offline test phrase"}
COOKIE = "__Host-watchdog"


async def test_recovery_requires_email_service(client, monkeypatch):
    monkeypatch.setattr(auth.smtp, "configured", lambda _: False)
    assert (await client.get("/auth/recovery")).json() == {"enabled": False}
    result = await client.post(
        "/auth/forgot-password", headers=HEADER, json={"email": ACCOUNT["email"]}
    )
    assert result.status_code == 503
    assert ACCOUNT["email"] not in result.text


async def test_recovery(client, db, monkeypatch):
    sent = []
    monkeypatch.setattr(auth.smtp, "configured", lambda _: True)
    assert (await client.get("/auth/recovery")).json() == {"enabled": True}
    monkeypatch.setattr(auth.smtp, "send", lambda _, message: sent.append(message))
    await register(client)
    await login(client)

    async def request(email):
        return await client.post(
            "/auth/forgot-password", json={"email": email}, headers=HEADER
        )

    unknown = await request("other@example.org")
    assert unknown.status_code == 202 and not sent
    for _ in range(2):
        response = await request(ACCOUNT["email"])
        assert response.status_code == 202 and response.json() == unknown.json()
    assert len(sent) == 1
    code = sent[0].get_content().splitlines()[2]
    challenge = db.scalar(select(auth.ChannelChallenge))
    assert challenge.code_hash != code and challenge.destination is None

    async def reset(token, password="replacement"):
        return await client.post(
            "/auth/reset-password",
            json=dict(email=ACCOUNT["email"], code=token, password=password),
            headers=HEADER,
        )

    invalid = await reset(code, "short")
    assert invalid.status_code == 422 and code not in invalid.text
    assert (await reset("a" * 32)).status_code == 400
    assert (await reset(code)).status_code == 204
    assert len(sent) == 2
    assert (await client.get("/auth/me")).status_code == 401
    assert (await reset(code)).status_code == 400
    assert (
        await client.post("/auth/login", json=ACCOUNT, headers=HEADER)
    ).status_code == 401
    await login(client, dict(ACCOUNT, password="replacement"))
    await request(ACCOUNT["email"])
    expired = db.scalar(select(auth.ChannelChallenge))
    expired.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert (await reset(sent[-1].get_content().splitlines()[2])).status_code == 400


async def register(client, credentials=ACCOUNT):
    response = await client.post("/auth/register", json=credentials, headers=HEADER)
    assert response.status_code == 201
    assert set(response.json()) == {"id", "email"}
    return response.json()


async def login(client, credentials=ACCOUNT):
    response = await client.post("/auth/login", json=credentials, headers=HEADER)
    assert response.status_code == 200
    return response


async def test_registration_login_rotation_and_revocation(client, db):
    account = await register(client)
    assert account["email"] == "reader@example.org"
    assert (await client.get("/auth/me")).status_code == 401
    response = await login(client)
    assert response.json() == account
    cookie = response.headers["set-cookie"].lower()
    for flag in ("secure", "httponly", "samesite=strict", "path=/", "max-age=604800"):
        assert flag in cookie
    assert "domain=" not in cookie
    token = client.cookies[COOKIE]
    assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
    assert (
        db.scalar(select(LoginSession.token_hash)) == sha256(token.encode()).hexdigest()
    )
    me = await client.get("/auth/me")
    assert me.json() == account
    assert me.headers["cache-control"] == "no-store"
    await login(client)
    replacement = client.cookies[COOKIE]
    assert token != replacement
    assert (
        await client.get("/auth/me", headers={"Cookie": f"{COOKIE}={token}"})
    ).status_code == 401
    logout = await client.post("/auth/logout", headers=HEADER)
    assert logout.status_code == 204 and not logout.content
    assert COOKIE not in client.cookies
    assert (
        await client.get("/auth/me", headers={"Cookie": f"{COOKIE}={replacement}"})
    ).status_code == 401
    assert db.scalar(select(LoginSession)) is None


async def test_logout_does_not_revoke_other_devices(client):
    await register(client)
    await login(client)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as device:
        await login(device)
        assert device.cookies[COOKIE] != client.cookies[COOKIE]
        assert (await device.post("/auth/logout", headers=HEADER)).status_code == 204
        assert (await device.get("/auth/me")).status_code == 401
    assert (await client.get("/auth/me")).status_code == 200


async def test_expired_session(client, db):
    await register(client)
    await login(client)
    session = db.scalar(select(LoginSession))
    session.created_at = datetime.now(UTC) - timedelta(days=10)
    session.expires_at = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    assert (await client.get("/auth/me")).status_code == 401


async def test_duplicate_registration_and_generic_login_failure(client):
    await register(client)
    duplicate = await client.post(
        "/auth/register",
        headers=HEADER,
        json={**ACCOUNT, "email": "reader@example.org"},
    )
    assert duplicate.status_code == 409
    wrong = await client.post(
        "/auth/login",
        headers=HEADER,
        json={**ACCOUNT, "password": "incorrect password"},
    )
    missing = await client.post(
        "/auth/login", headers=HEADER, json={**ACCOUNT, "email": "missing@example.org"}
    )
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json() == missing.json()
    assert not client.cookies


@pytest.mark.parametrize("length", [8, 20])
async def test_password_boundaries(client, length):
    credentials = {**ACCOUNT, "password": "x" * length}
    await register(client, credentials)
    await login(client, credentials)


async def test_existing_long_password_still_works(client, db):
    password = "x" * 256
    db.add(
        User(
            email=ACCOUNT["email"].lower(),
            password_hash=passwords.hash_password(password),
        )
    )
    db.commit()
    await login(client, {**ACCOUNT, "password": password})


@pytest.mark.parametrize(
    "fields",
    [
        {"password": "X" * 7},
        {"password": "X" * 21},
        {"email": "invalid"},
        {"user_id": "fake"},
    ],
)
async def test_rejected_input_is_not_echoed(client, fields):
    data = {**ACCOUNT, **fields}
    response = await client.post("/auth/register", headers=HEADER, json=data)
    assert response.status_code == 422
    assert data["password"] not in response.text


@pytest.mark.parametrize("route", ["login", "register", "logout"])
async def test_csrf(client, route):
    url = f"/auth/{route}"
    assert (await client.post(url, json=ACCOUNT)).status_code == 403
    response = await client.post(
        url, json=ACCOUNT, headers={**HEADER, "Origin": "https://other.example"}
    )
    assert response.status_code == 403


async def test_throttle_and_reset(client, monkeypatch):
    now = 100.0
    monkeypatch.setattr(passwords, "monotonic", lambda: now)
    monkeypatch.setattr(auth, "password_matches", lambda *args: False)
    for _ in range(5):
        assert (
            await client.post("/auth/login", json=ACCOUNT, headers=HEADER)
        ).status_code == 401
    limited = await client.post("/auth/login", json=ACCOUNT, headers=HEADER)
    assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
    now += 61
    assert (
        await client.post("/auth/login", json=ACCOUNT, headers=HEADER)
    ).status_code == 401


async def test_http_only_on_loopback(client):
    client.base_url = "http://test"
    assert (
        await client.post("/auth/register", headers=HEADER, json=ACCOUNT)
    ).status_code == 403
    client.base_url = "http://127.0.0.1:8000"
    client.headers["Origin"] = "http://127.0.0.1:5173"
    await register(client)
    await login(client)
    assert "watchdog_dev" in client.cookies
    assert (await client.get("/auth/me")).status_code == 200


async def test_watch_ownership(client, db):
    # Exercise the dependency on a test-only endpoint before watch CRUD exists.
    probe = FastAPI()
    probe.dependency_overrides[get_db] = app.dependency_overrides[get_db]

    @probe.get("/watch/{watch_id}")
    def read(watch: Annotated[Watch, Depends(auth.owned_watch)]):
        return str(watch.id)

    await register(client)
    await login(client)
    watch = Watch(
        user_id=db.scalar(select(User.id)),
        condition_json={"kind": "stock"},
        interval_seconds=300,
    )
    db.add(watch)
    db.flush()
    path = f"/watch/{watch.id}"
    async with AsyncClient(
        transport=ASGITransport(app=probe), base_url="https://test"
    ) as api:
        assert (await api.get(path)).status_code == 401
        api.cookies = client.cookies
        assert (await api.get(path)).json() == str(watch.id)
        other = {**ACCOUNT, "email": "second@example.org"}
        await register(client, other)
        await login(client, other)
        api.cookies = client.cookies
        denied = await api.get(path)
        missing = await api.get(f"/watch/{uuid4()}")
        assert denied.status_code == missing.status_code == 404
        assert denied.json() == missing.json()
