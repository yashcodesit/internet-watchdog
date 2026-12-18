from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app import quick_checks
from app.fetcher import Document, FetchError
from app.models import Job, Source, Watch

pytestmark = pytest.mark.anyio
HEADER = {"X-Watchdog-Request": "1"}
URL = "https://shop.example/product"
QUERY = {
    "url": URL,
    "authorized": True,
    "condition": {"kind": "keyword_appears", "keyword": "Results declared"},
}


async def login(client):
    credentials = {"email": "reader@example.org", "password": "strong-test-pass"}
    for path in ("register", "login"):
        assert (
            await client.post("/auth/" + path, headers=HEADER, json=credentials)
        ).is_success


async def test_check_requires_permission_and_leaves_no_watch(client, db, monkeypatch):
    robots = AsyncMock()
    page = AsyncMock(
        return_value=Document(
            URL,
            b"<title>Results DECLARED</title><body>Private text should stay out</body>",
        )
    )
    monkeypatch.setattr(quick_checks, "check_robots", robots)
    monkeypatch.setattr(quick_checks, "fetch", page)
    path = "/websites/check"
    assert (await client.post(path, headers=HEADER, json=QUERY)).status_code == 401
    await login(client)
    assert (await client.post(path, json=QUERY)).status_code == 403
    for change in [
        {"authorized": False},
        {"url": "https://localhost/"},
        {"url": "https://127.0.0.1/"},
        {"url": "https://shop.example/?token=secret"},
    ]:
        assert (
            await client.post(path, headers=HEADER, json=QUERY | change)
        ).status_code == 422
    robots.assert_not_awaited()
    result = await client.post(path, headers=HEADER, json=QUERY)
    assert result.json() == {"url": URL, "title": "Results DECLARED", "matched": True}
    assert (await client.post(path, headers=HEADER, json=QUERY)).status_code == 429
    page.assert_awaited_once_with(
        URL, allowed_urls=frozenset({URL}), follow_redirects=False
    )
    for model in (Source, Watch, Job):
        assert db.scalar(select(model)) is None


async def test_price_and_blocked_pages(client, monkeypatch):
    await login(client)
    robots = AsyncMock(side_effect=[FetchError("blocked"), None, None, None])
    product = b'<script type="application/ld+json">{"@type":"Product","offers":{"@type":"Offer","price":499.5,"priceCurrency":"INR"}}</script><p>Headphones</p>'
    page = AsyncMock(
        side_effect=[
            Document(URL, product),
            Document(URL, product),
            Document(URL, b"<p>Unknown</p>"),
        ]
    )
    monkeypatch.setattr(quick_checks, "check_robots", robots)
    monkeypatch.setattr(quick_checks, "fetch", page)

    async def check(host, currency="INR"):
        return await client.post(
            "/websites/check",
            headers=HEADER,
            json={
                "url": f"https://{host}.example/product",
                "authorized": True,
                "condition": dict(
                    kind="numeric_threshold",
                    operator="lte",
                    threshold="499.50",
                    currency=currency,
                ),
            },
        )

    assert (await check("blocked")).status_code == 422
    page.assert_not_awaited()
    result = (await check("shop")).json()
    assert (
        result["matched"] and result["price"] == "499.5" and result["in_stock"] is None
    )
    assert (await check("other", "USD")).status_code == 422
    assert (await check("missing")).status_code == 422
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", None)
    found = await client.post(
        "/shopping/search",
        headers=HEADER,
        json={"product": "shop", "budget": "450", "currency": "INR"},
    )
    listing = found.json()["offers"][0]
    assert listing["direct"] and listing["saved"]
    assert listing["history"][0]["price"] == "499.5"


async def test_shopping_fallback_and_price_filter(client, monkeypatch):
    await login(client)
    query = {"product": "Headphones", "currency": "INR", "budget": "500"}
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", None)

    async def search():
        return await client.post("/shopping/search", headers=HEADER, json=query)

    assert (await search()).json() == {"configured": False, "offers": []}
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", SecretStr("test-only"))

    def get(self, url, params):
        assert params["q"] == "Headphones" and params["gl"] == "in"
        item = dict(
            product_link="https://www.google.com/search?q=example",
            source="Store",
            title="Headphones",
            price="₹500",
            extracted_price=500,
        )
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "shopping_results": [
                    item,
                    item | dict(price="$200", extracted_price=200),
                    item | dict(product_link="javascript:alert(1)"),
                    item | dict(product_id="over", price="₹501", extracted_price=501),
                    item
                    | dict(
                        link="https://seller.example/product",
                        price="₹450",
                        extracted_price=450,
                    ),
                    item | dict(product_id="under", price="₹499", extracted_price=499),
                ]
            },
        )

    monkeypatch.setattr(httpx.Client, "get", get)
    result = await search()
    assert [row["price"] for row in result.json()["offers"]] == [
        "500",
        "499",
        "501",
        "450",
    ]
    assert result.json()["offers"][-1]["direct"]
    assert not result.json()["offers"][0]["direct"]
    assert all(len(o["history"]) == 2 for o in (await search()).json()["offers"])
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", None)
    other = {"email": "other@example.org", "password": "second-test-pass"}
    for action in ("register", "login"):
        assert (
            await client.post("/auth/" + action, headers=HEADER, json=other)
        ).is_success
    assert (await search()).json()["offers"] == []
    assert "test-only" not in result.text
