"""Private Telegram linking via one dedicated long-polling process."""

import json
import logging
import re
import time
from http.client import HTTPException, HTTPSConnection

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.notifications.linking import accept_start, verification_text


class BotError(Exception):
    """Provider failures must never expose the token-bearing URL."""

    def __init__(self, message: str, status: int | None = None, retry_after: int = 0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def configured(config: Settings) -> bool:
    return bool(
        config.telegram_bot_username
        and config.telegram_bot_token
        and re.fullmatch(
            r"[0-9]+:[A-Za-z0-9_-]+", config.telegram_bot_token.get_secret_value()
        )
    )


def call(config: Settings, method: str, **params):
    if not configured(config):
        raise BotError("Telegram is not configured")
    token = config.telegram_bot_token.get_secret_value()
    connection = HTTPSConnection("api.telegram.org", timeout=35)
    try:
        connection.request(
            "POST",
            f"/bot{token}/{method}",
            json.dumps(params),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            delay = 0
            if response.status == 429:
                data = json.loads(body)
                params = data.get("parameters") if isinstance(data, dict) else None
                seconds = (
                    params.get("retry_after") if isinstance(params, dict) else None
                )
                if type(seconds) is int and 0 < seconds <= 2**31 - 1:
                    delay = seconds
            raise BotError(
                f"Telegram returned HTTP {response.status}", response.status, delay
            )
        data = json.loads(body)
        if (
            not isinstance(data, dict)
            or data.get("ok") is not True
            or "result" not in data
        ):
            raise BotError("Invalid Telegram response")
        return data["result"]
    except (OSError, HTTPException, ValueError):
        raise BotError("Telegram request failed") from None
    finally:
        connection.close()


def handle_update(engine: Engine, config: Settings, update: dict) -> None:
    message = update.get("message", {})
    chat = message.get("chat", {})
    sender = message.get("from", {})
    chat_id = chat.get("id")
    if (
        chat.get("type") != "private"
        or type(chat_id) is not int
        or chat_id <= 0
        or sender.get("id") != chat_id
        or sender.get("is_bot") is not False
        or "forward_origin" in message
    ):
        return
    match = re.fullmatch(r"/start ([A-Za-z0-9_-]{32})", message.get("text", ""))
    if not match:
        return
    with Session(engine) as db, db.begin():
        code = accept_start(db, match[1], chat_id)
    if code:
        call(
            config,
            "sendMessage",
            chat_id=chat_id,
            text=verification_text(code),
            protect_content=True,
        )


def poll(engine: Engine, config: Settings, offset: int) -> int:
    updates = call(
        config, "getUpdates", offset=offset, timeout=25, allowed_updates=["message"]
    )
    for update in updates:
        handle_update(engine, config, update)
        offset = update["update_id"] + 1
    return offset


def main() -> None:
    from app.database import engine, settings

    try:
        identity = call(settings, "getMe")
    except BotError as exc:
        raise SystemExit(str(exc)) from None
    if identity.get("username", "").lower() != settings.telegram_bot_username.lower():
        raise SystemExit("Telegram bot username does not match the configured token")
    offset = 0
    try:
        while True:
            try:
                offset = poll(engine, settings, offset)
            except (BotError, SQLAlchemyError) as exc:
                logging.error(
                    "Link polling failed (%s). Retrying in 10 seconds.",
                    type(exc).__name__,
                )
                time.sleep(10)
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
