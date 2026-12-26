"""Same-origin HTTPS edge for the hosted API and bounded worker invocations."""

import asyncio
import os
import secrets
from time import monotonic

from fastapi import FastAPI, Header, HTTPException

os.environ["POSTGRES_CLOUD"] = "true"

from app.database import engine, settings
from app.main import app as backend
from app.notifications import delivery
from app.worker.runner import run_once


@backend.post("/internal/poll", include_in_schema=False)
def poll(authorization: str = Header("")):
    key = os.getenv("WATCHDOG_POLL_KEY")
    if not key or not secrets.compare_digest(
        authorization.encode(), f"Bearer {key}".encode()
    ):
        raise HTTPException(403)
    deadline = monotonic() + 30
    processed = 0
    while processed < 10 and monotonic() < deadline:
        if not asyncio.run(run_once(engine)):
            break
        processed += 1
    # Use the same leased outbox as the standalone sender. A retry may
    # be due even when no source was polled during this invocation.
    attempts = 0
    if delivery.providers(settings):
        while attempts < 5 and monotonic() < deadline + 5:
            if not delivery.run_once(engine, settings):
                break
            attempts += 1
    return {"processed": processed, "delivery_attempts": attempts}


site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
site.mount("/api", backend)


async def app(scope, receive, send):
    if scope["type"] == "http" and os.getenv("VERCEL") == "1":
        scope = dict(scope, scheme="https")
    await site(scope, receive, send)
