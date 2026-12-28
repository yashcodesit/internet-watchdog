from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app import main
from app.adapters.base import observe
from app.adapters.html import PublicPageAdapter
from app.evaluator.conditions import KeywordAppears
from app.monitor import Monitor
from app.schemas.observation import CheckContext


@pytest.mark.anyio
async def test_probe_alerts_once_after_change(client, monkeypatch):
    source = uuid4()
    monitor = Monitor(uuid4(), source, KeywordAppears(keyword="published"))
    for timestamp, expected in [(999, 0), (1000, 1), (1001, 0)]:
        monkeypatch.setattr(main, "time", lambda t=timestamp: t)
        response = await client.get("/health/monitor/1000")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        context = CheckContext(
            source_id=source,
            source_url="https://example.org/health/monitor/1000",
            fetched_at=datetime.fromtimestamp(timestamp, UTC),
        )
        check = observe(PublicPageAdapter(), context, response.content)
        assert len(monitor.process(check).events) == expected
