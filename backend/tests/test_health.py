from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError

from app.main import app, engine

pytestmark = pytest.mark.anyio


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as api:
        yield api


async def test_index(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert response.json() == {"name": "Internet Watchdog", "version": app.version}


async def test_liveness_does_not_query_database(client):
    with patch.object(engine, "connect") as connect:
        response = await client.get("/health/live")
        connect.assert_not_called()
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


async def test_ready_with_real_postgres(client):
    response = await client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


async def test_unavailable_database_hides_driver_details(client):
    error = OperationalError(None, None, Exception("sensitive connection details"))
    with patch.object(engine, "connect", side_effect=error):
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
