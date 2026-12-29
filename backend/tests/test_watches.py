from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.fetcher import Document
from app.models import EventRecord, HostLimit, Job, Source, Watch, WatchSource
from app.persistence import process_check
from app.schemas.observation import FailedCheck, Item, Observation

pytestmark = pytest.mark.anyio
HEADER = {"X-Watchdog-Request": "1"}


async def test_custom_website_scope_and_access(client, db):
    await sign_in(client, "subscriber@example.org")
    payload = dict(
        url="https://shop.example",
        authorized=True,
        interval_seconds=900,
        condition=dict(
            kind="numeric_threshold", operator="lt", currency="INR", threshold="500"
        ),
    )
    for bad in [
        {"authorized": False},
        {"interval_seconds": 899},
        {"url": "http://shop.example/"},
        {"url": "https://127.0.0.1/"},
        {"url": "https://user:password@shop.example/"},
        {"url": "https://shop.example/?token=hidden"},
        {"url": "https://jeemain.nta.nic.in/news"},
    ]:
        assert (
            await client.post("/websites", headers=HEADER, json=payload | bad)
        ).status_code == 422
    preview = await client.post("/websites/preview", headers=HEADER, json=payload)
    assert preview.json()["url"] == "https://shop.example/"
    assert db.scalar(select(Source)) is None
    response = await client.post("/websites", headers=HEADER, json=payload)
    assert response.status_code == 201
    watch = response.json()
    assert db.scalar(select(Job.status)) == "pending"
    assert (await client.get("/sources")).json()[0]["id"] == watch["source_id"]
    path = "/watches/" + watch["id"]
    product = Observation(
        source_id=UUID(watch["source_id"]),
        source_url=payload["url"],
        fetched_at=datetime.now(UTC),
        items=(Item(text="No offer"),),
    )
    process_check(db, UUID(watch["id"]), product)
    db.commit()
    details = (await client.get(path + "/details")).json()
    assert "No single structured" in details["product_status"]
    process_check(
        db,
        UUID(watch["id"]),
        Observation(
            source_id=product.source_id,
            source_url=product.source_url,
            fetched_at=product.fetched_at + timedelta(minutes=15),
            items=(Item(text="Product", currency="INR", value=450, in_stock=True),),
        ),
    )
    db.commit()
    assert (await client.get(path + "/details")).json()[
        "product_status"
    ] == "INR 450 · In stock"
    history = (await client.get(path + "/details")).json()["price_history"]
    assert [p["price"] for p in history] == ["450"]
    assert (
        await client.patch(path, headers=HEADER, json={"condition": {"kind": "stock"}})
    ).status_code == 200
    await sign_in(client, "second@example.org")
    assert (await client.get("/sources")).json() == []
    assert (await client.get(path + "/details")).status_code == 404
    copied = dict(
        source_id=watch["source_id"],
        interval_seconds=900,
        condition={"kind": "text_changed"},
    )
    assert (
        await client.post("/watches", headers=HEADER, json=copied)
    ).status_code == 404
    shared = await client.post("/websites", headers=HEADER, json=payload)
    assert shared.json()["source_id"] == watch["source_id"]
    assert db.scalar(select(func.count()).select_from(Job)) == 1


async def sign_in(client, email):
    data = {"email": email, "password": "offline test phrase"}
    assert (
        await client.post("/auth/register", headers=HEADER, json=data)
    ).status_code == 201
    assert (
        await client.post("/auth/login", headers=HEADER, json=data)
    ).status_code == 200


def source(db, **options):
    fields = dict(
        canonical_url=f"https://campus.example/{uuid4()}",
        adapter="html",
        minimum_interval_seconds=300,
        access_policy={"reviewed": True, "notes": "internal"},
        enabled=True,
    )
    row = Source(**(fields | options))
    db.add(row)
    db.flush()
    return row


@pytest.fixture
async def draft(client, db):
    await sign_in(client, "owner@example.org")
    return {
        "source_id": str(source(db).id),
        "interval_seconds": 300,
        "condition": {"kind": "keyword_appears", "keyword": " Results declared "},
    }


async def create(client, draft):
    response = await client.post("/watches", headers=HEADER, json=draft)
    assert response.status_code == 201, response.text
    return response.json()


async def test_manual_check_between_runs(client, db, draft, monkeypatch):
    feed = source(db, adapter="rss")
    draft.update(
        source_id=str(feed.id),
        condition={"kind": "keyword_appears", "keyword": "Admissions"},
    )
    watch = await create(client, draft)
    path = "/watches/" + watch["id"]
    body = Path(__file__).with_name("fixtures").joinpath("notices.xml").read_bytes()
    fetch = AsyncMock(return_value=Document(feed.canonical_url, body))
    monkeypatch.setattr("app.worker.checks.fetch", fetch)
    # Model the worker's completed run with time left before the next one.
    job = db.get(Job, feed.id)
    job.last_started_at = datetime.now(UTC) - timedelta(minutes=1)
    job.next_run_at = job.last_started_at + timedelta(seconds=watch["interval_seconds"])
    process_check(
        db,
        UUID(watch["id"]),
        Observation(
            source_id=feed.id,
            source_url=feed.canonical_url,
            fetched_at=job.last_started_at,
            items=(Item(title="Admissions"),),
        ),
    )
    db.commit()
    before = (await client.get(path + "/details")).json()
    assert before["check_count"] == 1
    assert (await client.post(path + "/check")).status_code == 403
    result = await client.post(path + "/check", headers=HEADER)
    assert result.status_code == 200, result.text
    assert "Keyword found" in result.json()["message"]
    assert result.json()["checked_at"]
    db.refresh(job)
    assert job.next_run_at.isoformat() == before["next_check_at"].replace("Z", "+00:00")
    assert (await client.get(path + "/details")).json() == before
    assert (await client.get(path + "/events")).json() == []
    assert (await client.post(path + "/check", headers=HEADER)).status_code == 429
    await sign_in(client, "different@example.org")
    assert (await client.post(path + "/check", headers=HEADER)).status_code == 404
    fetch.assert_awaited_once()


async def test_manual_public_data_preview_and_saved_event(
    client, db, draft, monkeypatch
):
    url = "https://campus.example/open-data"
    response = await client.post(
        "/websites",
        headers=HEADER,
        json=dict(
            url=url,
            authorized=True,
            interval_seconds=900,
            condition={"kind": "text_changed", "include_product": True},
        ),
    )
    assert response.status_code == 201
    watch = response.json()
    path = "/watches/" + watch["id"]
    start = datetime.now(UTC)

    def scheduled(minutes, seats):
        process_check(
            db,
            UUID(watch["id"]),
            Observation(
                source_id=UUID(watch["source_id"]),
                source_url=url,
                fetched_at=start + timedelta(minutes=minutes),
                items=(Item(link=url, text=f"Seats available · {seats}"),),
            ),
        )
        db.commit()

    scheduled(0, 12)
    monkeypatch.setattr("app.worker.checks.check_robots", AsyncMock())
    monkeypatch.setattr(
        "app.worker.checks.fetch",
        AsyncMock(return_value=Document(url, b'{"seatsAvailable":8}')),
    )
    manual = await client.post(path + "/check", headers=HEADER)
    assert manual.json()["message"] == "Seats available · 12 → 8"
    assert (await client.get(path + "/events")).json() == []
    scheduled(15, 8)
    (event,) = (await client.get(path + "/events")).json()
    assert event["evidence"]["changes"] == ["Seats available · 12 → 8"]
    assert (await client.get(path + "/details")).json()["check_count"] == 2
    (row,) = (await client.get("/watches")).json()
    assert row["stats"]["count"] == 2
    assert row["stats"]["checked_at"] == event["evidence"]["observed_at"]
    assert row["stats"]["failed"] is False
    assert row["stats"]["comparison"] == "changed"
    report = (await client.get(path + "/details")).json()["latest_report"]
    assert manual.json()["report"] == report
    assert report["changes"] == event["evidence"]["changes"]
    scheduled(30, 8)
    report = (await client.get(path + "/details")).json()["latest_report"]
    assert report["status"] == "unchanged" and report["summary"] == [
        "Seats available · 8"
    ]
    assert report["changes"] == []
    process_check(
        db,
        UUID(watch["id"]),
        FailedCheck(
            source_id=UUID(watch["source_id"]),
            source_url=url,
            fetched_at=start + timedelta(minutes=45),
            reason="fetch",
        ),
    )
    db.commit()
    assert (await client.get(path + "/details")).json()["latest_report"][
        "status"
    ] == "failed"
    scheduled(60, 5)
    report = (await client.get(path + "/details")).json()["latest_report"]
    assert report["previous_at"] == (start + timedelta(minutes=30)).isoformat()
    assert report["changes"] == ["Seats available · 8 → 5"]


async def test_manual_price_check_while_paused(client, draft, monkeypatch):
    payload = dict(
        url="https://shop.example/",
        authorized=True,
        interval_seconds=900,
        condition=dict(
            kind="numeric_threshold", operator="lt", currency="INR", threshold="500"
        ),
    )
    watch = (await client.post("/websites", headers=HEADER, json=payload)).json()
    path = "/watches/" + watch["id"]
    await client.patch(path, headers=HEADER, json={"status": "paused"})
    robots = AsyncMock()
    monkeypatch.setattr("app.worker.checks.check_robots", robots)
    product = b'<script type="application/ld+json">{"@type":"Product","offers":{"@type":"Offer","price":499,"priceCurrency":"INR"}}</script><p>Headphones</p>'
    monkeypatch.setattr(
        "app.worker.checks.fetch",
        AsyncMock(return_value=Document(payload["url"], product)),
    )
    result = await client.post(path + "/check", headers=HEADER)
    assert result.json()["message"] == "INR 499 · Condition met"
    robots.assert_awaited_once_with(payload["url"])
    assert (await client.get(path + "/details")).json()["state"] == "paused"


async def test_catalogue_and_preview_are_read_only(client, db, draft):
    feed = source(db, adapter="rss")
    excluded = [
        source(db, enabled=False),
        source(db, access_policy={}),
        source(db, adapter="unknown"),
        source(db, canonical_url="https://127.0.0.1/"),
        source(db, canonical_url="https://[::1]/"),
        source(db, canonical_url="https://localhost/"),
        source(db, canonical_url="https://user:secret@campus.example/notices"),
    ]
    response = await client.get("/sources")
    assert response.status_code == 200
    assert {s["id"] for s in response.json()} == {draft["source_id"], str(feed.id)}
    assert "internal" not in response.text and "secret" not in response.text
    for row in excluded:
        payload = draft | {"source_id": str(row.id)}
        for path in ("/watches/preview", "/watches"):
            assert (
                await client.post(path, headers=HEADER, json=payload)
            ).status_code == 404
    preview = await client.post("/watches/preview", headers=HEADER, json=draft)
    assert preview.status_code == 200
    assert preview.json()["condition"]["keyword"] == "Results declared"
    assert preview.json()["source"]["minimum_interval_seconds"] == 300
    assert preview.json()["source"]["condition_kinds"] == [
        "keyword_appears",
        "text_changed",
    ]
    assert db.scalar(select(Watch)) is None
    assert db.scalar(select(Job)) is None


async def test_declarations_only_on_reviewed_notice_boards(client, db, draft):
    condition = {"kind": "result_declared"}
    path = "/watches/preview"
    request = draft | {"condition": condition}
    assert (await client.post(path, headers=HEADER, json=request)).status_code == 422
    board = source(
        db, adapter="official_notice", canonical_url="https://nta.ac.in/", enabled=False
    )
    db.commit()
    request["source_id"] = str(board.id)
    assert (await client.post(path, headers=HEADER, json=request)).status_code == 404
    board.enabled = True
    db.commit()
    preview = await client.post(path, headers=HEADER, json=request)
    assert preview.json()["source"]["condition_kinds"] == [
        "result_declared",
        "admission_open",
    ]
    filters = dict(kind="admission_open", exam="CUET UG", year=2027, session=2)
    for invalid in [{"session": 0}, {"year": "2027"}, {"exam": " "}, {"session": True}]:
        response = await client.post(
            path, headers=HEADER, json=request | {"condition": filters | invalid}
        )
        assert response.status_code == 422
    saved = await client.post(
        "/watches", headers=HEADER, json=request | {"condition": filters}
    )
    assert saved.json()["condition"] == filters
    edit = await client.patch(
        "/watches/" + saved.json()["id"],
        headers=HEADER,
        json={"condition": filters | {"session": 1}},
    )
    assert edit.json()["condition"]["session"] == 1
    assert (
        await client.post("/watches", headers=HEADER, json=request)
    ).status_code == 201
    custom = {
        "condition": condition,
        "authorized": True,
        "interval_seconds": 900,
        "url": "https://example.org/",
    }
    assert (
        await client.post("/websites", headers=HEADER, json=custom)
    ).status_code == 422
    assert (
        await client.post(
            "/websites", headers=HEADER, json=custom | {"condition": filters}
        )
    ).status_code == 422


async def test_watch_lifecycle(client, db, draft):
    created = await create(client, draft)
    path = "/watches/" + created["id"]
    assert created["status"] == "active"
    assert db.scalar(select(Job.status)) == "pending"
    assert "user_id" not in created
    assert (await client.get("/watches")).json() == [created]
    assert (await client.get(path)).json() == created
    changes = {
        "condition": {"kind": "text_changed"},
        "interval_seconds": 600,
        "status": "paused",
        "alert_policy": {"rearm": False},
    }
    response = await client.patch(path, headers=HEADER, json=changes)
    assert response.status_code == 200
    updated = response.json()
    assert updated["status"] == "paused"
    assert db.scalar(select(Job.status)) == "paused"
    assert updated["condition"] == changes["condition"]
    assert updated["interval_seconds"] == 600
    assert (await client.get(path)).json() == updated
    resumed = await client.patch(
        path,
        headers=HEADER,
        json={"status": "active", "alert_policy": {"alert_initial": True}},
    )
    assert resumed.json()["status"] == "active"
    assert db.scalar(select(Job.status)) == "pending"
    assert resumed.json()["alert_policy"] == {"alert_initial": True, "rearm": False}
    assert (await client.delete(path, headers=HEADER)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert db.scalar(select(WatchSource)) is None
    assert db.scalar(select(Job.status)) == "paused"
    assert db.scalar(select(Source)) is not None


async def test_rejected_edits_leave_watch_unchanged(client, draft):
    created = await create(client, draft)
    path = "/watches/" + created["id"]
    for edit in [
        {},
        {"condition": None},
        {"source_id": str(uuid4())},
        {"interval_seconds": 299},
        {"status": "deleted"},
        {"user_id": str(uuid4())},
        {"alert_policy": {"rearm": 1}},
    ]:
        response = await client.patch(path, headers=HEADER, json=edit)
        assert response.status_code == 422, response.text
    assert (await client.get(path)).json() == created


async def test_preview_and_create_have_identical_validation(client, draft):
    for bad in [
        {"interval_seconds": True},
        {"interval_seconds": 299},
        {"interval_seconds": 2**31},
        {"condition": {"kind": "keyword_appears", "keyword": " "}},
        {"condition": {"kind": "keyword_appears", "keyword": "a\x00b"}},
        {"condition": {"kind": "stock"}},
        {"condition": {"kind": "unsupported"}},
        {"url": "https://unreviewed.example/"},
        {"user_id": str(uuid4())},
    ]:
        for path in ("/watches/preview", "/watches"):
            response = await client.post(path, headers=HEADER, json=draft | bad)
            assert response.status_code == 422, response.text
    assert (await client.get("/watches")).json() == []


async def test_cannot_resume_disabled_source(client, db, draft):
    created = await create(client, draft)
    path = "/watches/" + created["id"]
    db.scalar(select(Source)).enabled = False
    db.commit()
    assert (
        await client.patch(path, headers=HEADER, json={"status": "paused"})
    ).status_code == 200
    assert (
        await client.patch(path, headers=HEADER, json={"status": "active"})
    ).status_code == 404
    assert (await client.get(path)).json()["status"] == "paused"
    assert (await client.delete(path, headers=HEADER)).status_code == 204


async def test_cross_account_access(client, draft):
    created = await create(client, draft)
    path = "/watches/" + created["id"]
    await sign_in(client, "other@example.org")
    assert (await client.get("/watches")).json() == []
    assert (await client.get(path + "/details")).status_code == 404
    for method, body in [
        ("GET", None),
        ("PATCH", {"status": "paused"}),
        ("DELETE", None),
    ]:
        denied = await client.request(method, path, headers=HEADER, json=body)
        missing = await client.request(
            method, "/watches/" + str(uuid4()), headers=HEADER, json=body
        )
        assert denied.status_code == missing.status_code == 404
        assert denied.json() == missing.json()


async def test_session_required(client):
    assert (await client.get(f"/watches/{uuid4()}/details")).status_code == 401
    for path in ("/sources", "/watches", "/watches/" + str(uuid4())):
        assert (await client.get(path)).status_code == 401
    for path in ("/watches/preview", "/watches"):
        assert (await client.post(path, headers=HEADER, json={})).status_code == 401


async def test_writes_require_csrf_header(client, draft):
    assert (await client.post("/watches", json=draft)).status_code == 403
    watch = await create(client, draft)
    path = "/watches/" + watch["id"]
    assert (await client.patch(path, json={"status": "paused"})).status_code == 403
    assert (await client.delete(path)).status_code == 403
    assert (await client.get(path)).json() == watch


async def test_watch_specific_details(client, db, draft):
    fast = await create(client, draft)
    slow = await create(client, draft | {"interval_seconds": 750})
    path = f"/watches/{slow['id']}"

    async def details():
        response = await client.get(path + "/details")
        assert response.status_code == 200
        assert "internal" not in response.text and "lease_token" not in response.text
        return response.json()

    initial = await details()
    assert initial["check_count"] == 0
    assert initial["last_check_at"] is None and initial["next_check_at"]
    source = db.get(Source, UUID(draft["source_id"]))
    now = db.scalar(select(func.clock_timestamp()))
    context = dict(source_id=source.id, source_url=source.canonical_url, fetched_at=now)
    process_check(
        db, UUID(slow["id"]), Observation(**context, items=(Item(text="Pending"),))
    )
    job = db.get(Job, source.id)
    job.last_started_at = now
    job.next_run_at = now + timedelta(seconds=300)
    db.commit()
    status = await details()
    assert datetime.fromisoformat(status["last_check_at"]) == now
    assert status["check_count"] == 1
    assert (await client.get(f"/watches/{fast['id']}/details")).json()[
        "check_count"
    ] == 0
    assert datetime.fromisoformat(status["next_check_at"]) == now + timedelta(
        seconds=900
    )
    assert (await client.get(f"/watches/{fast['id']}/details")).json()[
        "last_check_at"
    ] is None

    context["fetched_at"] = now + timedelta(seconds=1)
    process_check(db, UUID(slow["id"]), FailedCheck(**context, reason="fetch"))
    job.next_run_at = job.retry_until = now + timedelta(seconds=600)
    db.commit()
    retry = await details()
    assert retry["check_count"] == 2
    assert retry["state"] == "retrying" and retry["last_error"] == "fetch"
    assert datetime.fromisoformat(retry["next_check_at"]) == job.retry_until
    cooldown = now + timedelta(hours=1)
    db.add(HostLimit(hostname="campus.example", next_allowed_at=cooldown))
    db.commit()
    assert datetime.fromisoformat((await details())["next_check_at"]) == cooldown
    job.status = "failed"
    db.commit()
    assert (await details())["state"] == "failed"
    assert (await details())["next_check_at"] is None
    source.enabled = False
    db.commit()
    unavailable = await details()
    assert unavailable["state"] == "unavailable" and unavailable["source"] is None
    await client.patch(path, headers=HEADER, json={"status": "paused"})
    paused = await details()
    assert paused["state"] == "paused" and paused["next_check_at"] is None


async def test_owner_history_and_rule_reset(client, db, draft):
    created = await create(client, draft)
    path = "/watches/" + created["id"]
    history = path + "/events"
    assert (await client.get(history)).json() == []
    source = db.scalar(select(Source))

    def record(minute, text):
        check = Observation(
            source_id=source.id,
            source_url=source.canonical_url,
            fetched_at=datetime(2026, 12, 17, tzinfo=UTC) + timedelta(minutes=minute),
            items=(Item(text=text),),
        )
        result = process_check(db, UUID(created["id"]), check)
        db.commit()
        return result

    record(0, "Pending")
    (event,) = record(1, "Results declared").events
    assert (await client.get(history)).json()[0]["evidence"] == event.model_dump(
        mode="json"
    )
    edited = await client.patch(
        path, headers=HEADER, json={"condition": {"kind": "text_changed"}}
    )
    assert edited.status_code == 200
    assert record(0, "Old").skipped == "stale"
    assert not record(2, "New baseline").events
    assert record(3, "Updated notice").events
    rows = (await client.get(history)).json()
    assert len(rows) == 2
    assert {row["evidence"]["condition"]["kind"] for row in rows} == {
        "text_changed",
        "keyword_appears",
    }
    assert (await client.get(history + "?limit=1&offset=1")).json() == rows[1:]
    assert (await client.get(history + "?limit=101")).status_code == 422
    alerts = (await client.get("/alerts")).json()
    assert [alert["id"] for alert in alerts] == [row["id"] for row in rows]
    assert all(alert["watch_id"] == created["id"] for alert in alerts)
    # Both events can share a transaction timestamp in the isolated test.
    assert {alert["headline"] for alert in alerts} == {
        "Website updated",
        "Found “Results declared”",
    }
    assert (await client.get(f"/alerts?account={uuid4()}")).status_code == 403
    assert not any(row["read"] for row in alerts)
    account = (await client.get("/auth/me")).json()["id"]
    body = {"account": account, "ids": [alerts[0]["id"]]}
    for _ in range(2):
        assert (
            await client.post("/alerts/read", headers=HEADER, json=body)
        ).status_code == 204
    assert [row["read"] for row in (await client.get("/alerts")).json()] == [
        True,
        False,
    ]
    assert (
        await client.post("/alerts/read", headers=HEADER, json={**body, "ids": []})
    ).status_code == 422
    await sign_in(client, "other@example.org")
    assert (
        await client.post("/alerts/read", headers=HEADER, json=body)
    ).status_code == 403
    foreign_id = alerts[1]["id"]
    other = (await client.get("/auth/me")).json()["id"]
    response = await client.post(
        "/alerts/read", headers=HEADER, json={"account": other, "ids": [foreign_id]}
    )
    assert response.status_code == 204
    assert db.get(EventRecord, UUID(foreign_id)).read_at is None
    assert (await client.get("/alerts")).json() == []
    assert (await client.get(history)).status_code == 404
    assert (await client.post("/auth/logout", headers=HEADER)).status_code == 204
    assert (await client.get(history)).status_code == 401
    assert (await client.get("/alerts")).status_code == 401
