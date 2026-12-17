from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app import channels
from app.models import ChannelChallenge, NotificationChannel, User
from app.notifications import linking, smtp, telegram
from app.security.passwords import AttemptLimiter

HEADER = {"X-Watchdog-Request": "1"}
TG = {"channel_type": "telegram"}
EMAIL = {"channel_type": "email"}


@pytest.fixture
def config(monkeypatch):
    settings = channels.settings.model_copy(
        update={
            "telegram_bot_username": "TestWatchdogBot",
            "telegram_bot_token": SecretStr("123:dummy"),
            "smtp_host": "smtp.example.org",
            "smtp_from": "alerts@example.org",
            "smtp_port": 587,
            "smtp_username": "mailer",
            "smtp_password": SecretStr("dummy"),
        }
    )
    monkeypatch.setattr(channels, "settings", settings)
    monkeypatch.setattr(channels, "_attempts", AttemptLimiter())
    return settings


async def sign_in(client, email="owner@example.org"):
    data = {"email": email, "password": "offline test passphrase"}
    assert (
        await client.post("/auth/register", headers=HEADER, json=data)
    ).status_code == 201
    assert (
        await client.post("/auth/login", headers=HEADER, json=data)
    ).status_code == 200


@pytest.mark.anyio
async def test_email_works_without_telegram(client, config, monkeypatch):
    path = "/channels/availability"
    assert (await client.get(path)).status_code == 401
    await sign_in(client)
    config.telegram_bot_token = None
    assert (await client.get(path)).json() == {"email": True, "telegram": False}
    send = MagicMock()
    monkeypatch.setattr(smtp, "send_code", send)
    assert (
        await client.post("/channels", headers=HEADER, json=EMAIL)
    ).status_code == 202
    code = send.call_args.args[-1]
    response = await client.post(
        "/channels/verify", headers=HEADER, json=EMAIL | {"code": code}
    )
    assert response.json()["enabled"]
    assert (await client.get("/channels")).json() == [response.json()]
    config.smtp_password = None
    assert (await client.get(path)).json() == {"email": False, "telegram": False}


async def start(client):
    response = await client.post("/channels", json=TG, headers=HEADER)
    assert response.status_code == 202
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["expires_in"] == 600
    url = response.json()["start_url"]
    assert url.startswith("https://t.me/TestWatchdogBot?start=")
    return url.split("=")[1]


def update(token):
    return {
        "update_id": 70,
        "message": {
            "chat": {"id": 111, "type": "private"},
            "from": {"id": 111, "is_bot": False},
            "text": f"/start {token}",
        },
    }


@pytest.mark.anyio
async def test_private_bot_link_requires_owner_and_both_proofs(
    client, db, migrated, config, monkeypatch
):
    await sign_in(client)
    token = await start(client)
    assert db.scalar(select(ChannelChallenge.start_hash)) == linking.digest(token)
    response = await client.post(
        "/channels/verify", json=TG | {"code": token}, headers=HEADER
    )
    assert response.status_code == 400
    owner = dict(client.cookies)
    call = MagicMock(return_value=[update(token)])
    monkeypatch.setattr(telegram, "call", call)
    assert telegram.poll(migrated[0], config, 35) == 71
    call.assert_any_call(
        config, "getUpdates", offset=35, timeout=25, allowed_updates=["message"]
    )
    assert (
        call.call_args.args[1] == "sendMessage"
        and call.call_args.kwargs["chat_id"] == 111
    )
    code = call.call_args.kwargs["text"].splitlines()[-1]
    assert code != token
    assert db.scalar(select(ChannelChallenge.code_hash)) == linking.digest(code)
    telegram.handle_update(migrated[0], config, update(token))
    assert call.call_count == 2
    assert (await client.get("/channels")).json() == []
    client.cookies.clear()
    await sign_in(client, "other@example.org")
    other = dict(client.cookies)
    payload = TG | {"code": code}
    assert (
        await client.post("/channels/verify", json=payload, headers=HEADER)
    ).status_code == 400
    client.cookies.clear()
    client.cookies.update(owner)
    response = await client.post("/channels/verify", json=payload, headers=HEADER)
    assert response.status_code == 200
    channel = response.json()
    assert (
        channel["enabled"]
        and channel["destination"] == "111"
        and channel["verified_at"]
    )
    assert code not in response.text
    assert (
        await client.post("/channels/verify", json=payload, headers=HEADER)
    ).status_code == 400
    path = f"/channels/{channel['id']}"
    client.cookies.clear()
    client.cookies.update(other)
    assert (await client.get("/channels")).json() == []
    assert (
        await client.patch(path, headers=HEADER, json={"enabled": False})
    ).status_code == 404
    assert (await client.delete(path, headers=HEADER)).status_code == 404
    client.cookies.clear()
    client.cookies.update(owner)
    assert (await client.get("/channels")).json() == [channel]
    for enabled in (False, True):
        result = await client.patch(path, headers=HEADER, json={"enabled": enabled})
        assert result.json()["enabled"] is enabled
    assert (await client.delete(path, headers=HEADER)).status_code == 204
    assert db.scalar(select(NotificationChannel)) is None


@pytest.mark.anyio
async def test_invalid_chat_replacement_and_expiry(
    client, db, config, migrated, monkeypatch
):
    await sign_in(client)
    old = await start(client)
    token = await start(client)
    mock = MagicMock()
    monkeypatch.setattr(telegram, "call", mock)
    telegram.handle_update(migrated[0], config, update(old))
    for fields in (
        {"chat": {"type": "group", "id": 111}},
        {"from": {"id": 222, "is_bot": False}},
        {"forward_origin": {}},
        {"from": {"id": 111, "is_bot": True}},
    ):
        incoming = update(token)
        incoming["message"].update(fields)
        telegram.handle_update(migrated[0], config, incoming)
    assert db.scalar(select(ChannelChallenge.start_hash)) == linking.digest(token)
    db.scalar(select(ChannelChallenge)).expires_at = datetime.now(UTC) - timedelta(
        seconds=5
    )
    db.commit()
    telegram.handle_update(migrated[0], config, update(token))
    mock.assert_not_called()
    await start(client)
    assert (await client.post("/channels", headers=HEADER, json=TG)).status_code == 429


@pytest.mark.anyio
async def test_account_email_starttls_confirmation_and_relink(
    client, config, monkeypatch, db
):
    await sign_in(client)
    transport = MagicMock()
    monkeypatch.setattr(smtp, "SMTP", transport)
    for _ in range(2):
        response = await client.post("/channels", headers=HEADER, json=EMAIL)
        assert response.status_code == 202
        transport.assert_called_with("smtp.example.org", 587, timeout=10)
        session = transport.return_value.__enter__.return_value
        assert [c[0] for c in session.method_calls[-3:]] == [
            "starttls",
            "login",
            "send_message",
        ]
        assert session.starttls.call_args.kwargs["context"].check_hostname
        message = session.send_message.call_args.args[0]
        assert message["To"] == "owner@example.org"
        code = message.get_content().strip().splitlines()[-1]
        assert code not in response.text
        verified = await client.post(
            "/channels/verify", headers=HEADER, json=EMAIL | {"code": code}
        )
        assert verified.status_code == 200 and verified.json()["enabled"]
    assert len((await client.get("/channels")).json()) == 1
    assert db.scalar(select(ChannelChallenge)) is None


@pytest.mark.anyio
async def test_no_proof_on_smtp_failure(client, db, config, monkeypatch):
    await sign_in(client)
    transport = MagicMock()
    session = transport.return_value.__enter__.return_value
    session.starttls.side_effect = OSError("secret diagnostic")
    monkeypatch.setattr(smtp, "SMTP", transport)
    response = await client.post("/channels", headers=HEADER, json=EMAIL)
    assert response.status_code == 502 and "secret" not in response.text
    session.login.assert_not_called()
    session.send_message.assert_not_called()
    assert db.scalar(select(ChannelChallenge)) is None


@pytest.mark.anyio
async def test_requires_session_csrf_configuration_and_server_destination(
    client, config
):
    assert (await client.post("/channels", headers=HEADER, json=TG)).status_code == 401
    await sign_in(client)
    assert (await client.post("/channels", json=TG)).status_code == 403
    bad = TG | {"destination": "sensitive"}
    response = await client.post("/channels", headers=HEADER, json=bad)
    assert response.status_code == 422 and "sensitive" not in response.text
    config.telegram_bot_token = config.smtp_password = None
    for payload in (EMAIL, TG):
        assert (
            await client.post("/channels", headers=HEADER, json=payload)
        ).status_code == 503


@pytest.mark.anyio
async def test_expired_code_cannot_create_channel(client, config, db, monkeypatch):
    await sign_in(client)
    send = MagicMock()
    monkeypatch.setattr(smtp, "send_code", send)
    assert (
        await client.post("/channels", headers=HEADER, json=EMAIL)
    ).status_code == 202
    code = send.call_args.args[-1]
    db.scalar(select(ChannelChallenge)).expires_at = datetime.now(UTC) - timedelta(
        seconds=1
    )
    db.commit()
    response = await client.post(
        "/channels/verify", headers=HEADER, json=EMAIL | {"code": code}
    )
    assert response.status_code == 400
    assert db.scalar(select(NotificationChannel)) is None


@pytest.mark.anyio
async def test_cannot_enable_unverified_channel(client, db):
    await sign_in(client)
    channel = NotificationChannel(
        user_id=db.scalar(select(User.id)),
        channel_type="email",
        destination="nobody@example.org",
    )
    db.add(channel)
    db.flush()
    response = await client.patch(
        f"/channels/{channel.id}", headers=HEADER, json={"enabled": True}
    )
    assert response.status_code == 409


def test_bot_transport_does_not_expose_token(config, monkeypatch):
    transport = MagicMock()
    monkeypatch.setattr(telegram, "HTTPSConnection", transport)
    transport.return_value.request.side_effect = OSError("123:dummy")
    with pytest.raises(telegram.BotError) as error:
        telegram.call(config, "getMe")
    assert "dummy" not in str(error.value)
    transport.return_value.close.assert_called_once()
