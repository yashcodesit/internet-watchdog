import os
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


@pytest.fixture(autouse=True)
def isolate_shopping(monkeypatch):
    monkeypatch.setattr(quick_checks, "search_stores", AsyncMock(return_value=([], 4)))
    monkeypatch.setattr(quick_checks, "_limits", quick_checks.AttemptLimiter())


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

    response = (await search()).json()
    assert (
        response["configured"]
        and response["stores_checked"] == 4
        and not response["offers"]
    )
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", SecretStr("test-only"))

    query["currency"] = "USD"

    def get(self, url, params):
        assert params["q"] == "Headphones" and params["gl"] == "us"
        item = dict(
            product_link="https://www.google.com/search?q=example",
            source="Store",
            title="Headphones",
            price="$500",
            extracted_price=500,
        )
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "shopping_results": [
                    item,
                    item | dict(price="₹200", extracted_price=200),
                    item | dict(product_link="javascript:alert(1)"),
                    item | dict(product_id="over", price="$501", extracted_price=501),
                    item
                    | dict(
                        link="https://seller.example/product",
                        price="$450",
                        extracted_price=450,
                    ),
                    item | dict(product_id="under", price="$499", extracted_price=499),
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


async def test_direct_store_prices(client, monkeypatch):
    from app import store_search

    await login(client)
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", None)
    monkeypatch.setattr(quick_checks, "search_stores", store_search.search_stores)
    original = httpx.AsyncClient

    def respond(request):
        host = request.url.host
        if host not in store_search.STORES:
            return httpx.Response(503)
        assert request.url.params["search"] == "Samsung Galaxy s24"
        if host == store_search.STORES[0]:
            return httpx.Response(503)
        row = dict(
            name="Samsung Galaxy S24 5G 128GB",
            permalink=f"https://{host}/product/phone",
            prices=dict(currency_code="INR", currency_minor_unit=2, price="4499900"),
            is_in_stock=True,
            is_purchasable=True,
        )
        if host == store_search.STORES[1]:
            row["prices"].update(currency_minor_unit=0, price="54999")
        return httpx.Response(
            200,
            json=[
                row,
                row | dict(is_in_stock=False),
                row | dict(permalink="https://other.example/product"),
                row | dict(name="Samsung Galaxy S24 case"),
                row | dict(name="Samsung Galaxy S24 Ultra"),
            ],
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(respond), **kw),
    )
    for i in (1, 2):
        response = await client.post(
            "/shopping/search",
            headers=HEADER,
            json=dict(product="samsung s24", budget=50000, currency="INR"),
        )
        data = response.json()
        assert data["stores_checked"] == 3
        assert data["product_links"]
        assert all(
            link["price"] is None
            and link["url"].startswith(
                ("https://www.amazon.in/dp/", "https://www.flipkart.com/")
            )
            for link in data["product_links"]
        )
        assert [o["price"] for o in data["offers"]] == ["54999", "44999.00", "44999.00"]
        assert all(
            o["checked_at"] and o["in_stock"] and len(o["history"]) == i
            for o in data["offers"]
        )
    assert not store_search.matches("Samsung S24 256gb", "Samsung Galaxy S24 128GB")


@pytest.mark.skipif(
    os.getenv("TEST_INR_STORES") != "1", reason="Optional retailer network check"
)
async def test_indian_store_search_live(client, monkeypatch):
    from app import store_search

    await login(client)
    monkeypatch.setattr(quick_checks.settings, "serpapi_key", None)
    monkeypatch.setattr(quick_checks, "search_stores", store_search.search_stores)
    response = await client.post(
        "/shopping/search",
        headers=HEADER,
        json=dict(product="samsung s24", budget=50000, currency="INR"),
    )
    assert response.status_code == 200
    data = response.json()
    assert data["stores_checked"] and data["offers"]
    seen = set()
    for item in data["offers"]:
        assert item.get("in_stock") is not False and item["checked_at"]
        assert item["direct"] or item["via"] == "Smartprix"
        if item["store"] not in seen:
            print(item["store"], item["price"])
            seen.add(item["store"])


async def test_marketplace_price_sources():
    from app.store_search import CROMA, SMART, parse_prices

    html = """<h1>Samsung Galaxy S24</h1><div class="active"><a class="clamp-2">8GB RAM +256GB</a></div>
    <div class="sm-pc-item"><a class="logo"><img alt="amazon"></a><div class="price">₹57,999</div>
    <a href="https://l.smartprix.com/l?k=example" class="btn">View</a></div>"""

    def read(markup, query="Samsung S24"):
        return parse_prices(SMART, SMART + "/mobiles/samsung-s24", query, markup)

    for store in ("Amazon", "Flipkart"):
        (quote,) = read(html.replace("amazon", store.lower()), "Samsung S24 256GB")
        assert quote["store"] == store and quote["price"] == "57999"
        assert quote["via"] == "Smartprix" and not quote["direct"]
        assert quote["url"].startswith("https://l.smartprix.com/l?")
    assert not read(html.replace("amazon", "fake-amazon"))
    assert not read(html.replace("S24", "S24 Edge"))
    assert not read(html.replace("S24", "S24 Slim"))
    html = html.replace("amazon", "other")
    assert read(html)[0]["price"] == "57999"
    assert not read(html, "Samsung S24 128GB")
    assert not read(html.replace("View", "Out of stock"))
    assert not read(html.replace("l.smartprix.com", "other.example"))
    data = """<script type="application/ld+json">{"@type":"Product","name":"Samsung Galaxy S24",
    "description":"line one
line two","offers":{"@type":"Offer","priceCurrency":"INR","price":"64999.00"}}}</script>"""
    (croma,) = parse_prices(CROMA, CROMA + "/phone/p/123", "Samsung S24", data)
    assert (
        croma["store"] == "Croma" and croma["direct"] and croma["price"] == "64999.00"
    )
    assert not parse_prices(
        CROMA, CROMA + "/phone/p/123", "Samsung S24", data.replace("INR", "USD")
    )


async def test_direct_india_retailers(monkeypatch):
    from app import store_search as stores
    from app.database import settings

    monkeypatch.setattr(stores, "FLIPKART_PATHS", ())
    monkeypatch.setattr(settings, "amazon_tracking_approved", False)
    monkeypatch.setattr(settings, "amazon_client_id", SecretStr("fake"))
    monkeypatch.setattr(settings, "amazon_client_secret", SecretStr("fake"))
    monkeypatch.setattr(settings, "amazon_partner_tag", "testing")
    url = "https://www.amazon.in/dp/B123456789?tag=testing"
    item = dict(
        asin="B123456789",
        detailPageURL=url,
        itemInfo=dict(title=dict(displayValue="Samsung Galaxy S24 128GB")),
        offersV2=dict(
            listings=[
                dict(
                    isBuyBoxWinner=True,
                    availability=dict(type="IN_STOCK"),
                    price=dict(money=dict(currency="INR", amount=47999)),
                )
            ]
        ),
    )
    path = "/samsung-galaxy-s24-128-gb/p/itm12345"

    def respond(request):
        if request.url.host == "api.amazon.co.uk":
            return httpx.Response(200, json={"access_token": "fixture"})
        if request.url.host == "creatorsapi.amazon":
            assert request.headers["x-marketplace"] == "www.amazon.in"
            return httpx.Response(
                200,
                json={
                    "searchResult": {
                        "items": [
                            item,
                            item | dict(detailPageURL="https://redirect.example/"),
                            item | dict(asin="B999999999"),
                        ]
                    }
                },
            )
        assert request.url.host == "www.flipkart.com"
        if request.url.path == "/search":
            return httpx.Response(
                200,
                text=f'<a href="{path}?tracking=123">Model</a><a href="https://other.example{path}">Invalid</a>',
            )
        assert request.url.path == path and not request.url.query
        return httpx.Response(
            200,
            text="""<script type="application/ld+json">[{"@type":"Product","name":"Samsung Galaxy S24 (128 GB)","offers":{"@type":"Offer","priceCurrency":"INR","price":48999,"availability":"https://schema.org/InStock"}}]</script>""",
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await stores.amazon(client, "Samsung S24") is None
        monkeypatch.setattr(settings, "amazon_tracking_approved", True)
        (amz,) = await stores.amazon(client, "Samsung S24")
        (fk,) = await stores.flipkart(client, "Samsung S24")
        assert amz["direct"] and amz["url"] == url and amz["price"] == "47999"
        assert (
            fk["direct"]
            and fk["url"] == stores.FLIPKART + path
            and fk["price"] == "48999"
        )


async def test_amazon_public_prices_and_unavailable_links():
    from app.store_search import amazon_page, public_amazon

    listing = """<div data-component-type="s-search-result" data-asin="B123456789"><a href="/phone/dp/B123456789/ref=test"><h2>Example Phone 128GB</h2></a></div>"""
    detail = """<span id="productTitle">Example Phone 128GB</span><input id="ASIN" value="B123456789">
        <span id="availability">In Stock</span><div id="corePriceDisplay_desktop_feature_div">
        <span class="priceToPay"><span class="a-offscreen">₹49,999</span></span>
        <span class="a-text-price"><span class="a-offscreen">₹79,999</span></span></div>"""

    def respond(request):
        assert request.url.host == "www.amazon.in"
        if request.url.path == "/s":
            return httpx.Response(200, text=listing)
        assert request.url.path == "/dp/B123456789"
        return httpx.Response(200, text=detail)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        (offer,) = await public_amazon(client, "Example Phone")
        assert (
            offer["price"] == "49999"
            and offer["url"] == "https://www.amazon.in/dp/B123456789"
        )
        assert not amazon_page(detail, "B000000000", "Example Phone")
        assert not amazon_page(
            detail.replace("In Stock", "Out of stock"), "B123456789", "Example Phone"
        )
        detail = detail.replace("priceToPay", "unrelated")
        (link,) = await public_amazon(client, "Example Phone")
        assert link["url"] == offer["url"] and link["price"] is None
        detail = "<html>Access denied</html>"
        assert (await public_amazon(client, "Example Phone")) == [link]
        assert await public_amazon(client, "Unrelated model") is None


async def test_general_product_matching():
    from app.store_search import amazon_candidates, matches

    assert matches("Sony WH1000XM5", "Sony WH-1000XM5 headphones with case")
    assert matches("Logitech M170", "Logitech M 170 optical mouse")
    assert not matches("Logitech M170", "Logitech M1700 optical mouse")
    assert matches("USB C cable", "USB-C cable 1 m")
    assert matches("Kindle sleeve", "Protective sleeve for Kindle")
    assert not matches("Kindle", "Case for Kindle Paperwhite")
    assert not matches("Kindle", "Zorbes Sleeve for Kindle")
    assert not matches("iPhone 16", "iPhone 16 Pro")
    assert matches("Water bottle 500 ml", "Steel water bottle 500ml")
    assert not matches("Water bottle 500ml", "Steel water bottle 750ml")
    book = '<div data-asin="123456789X"><a href="/dp/123456789X"><h2>Example Book</h2></a></div>'
    assert amazon_candidates(book, "Example Book") == {"123456789X": "Example Book"}
    assert not amazon_candidates(
        book.replace("/dp/123456789X", "/dp/0123456789"), "Example Book"
    )


async def test_catalogue_outage_uses_only_same_account_listing_links(monkeypatch):
    from collections import OrderedDict

    from app import store_search as stores

    monkeypatch.setattr(stores, "_known", OrderedDict())
    available = True

    def respond(request):
        if not available:
            return httpx.Response(503)
        if request.url.host == "www.flipkart.com":
            assert request.url.params["q"] == "Nike running shoes"
            return httpx.Response(
                200, text='<a href="/nike-running-shoes/p/itm123abc?pid=123">Shoes</a>'
            )
        assert request.url.params["k"] == "Nike running shoes"
        return httpx.Response(
            200,
            text='<div data-asin="B000000123"><a href="/dp/B000000123"><h2>Nike running shoes</h2></a></div>',
        )

    def route(request):
        if request.url.path in ("/search", "/s"):
            return respond(request)
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as client:
        for source, link in (
            (stores.public_amazon, "https://www.amazon.in/dp/B000000123"),
            (
                stores.flipkart,
                "https://www.flipkart.com/nike-running-shoes/p/itm123abc",
            ),
        ):
            available = True
            (result,) = await source(client, "Nike running shoes", "owner")
            assert result["price"] is None and result["url"] == link
            available = False
            assert await source(client, "Nike running shoes", "owner") == [result]
            assert not await source(client, "Nike running shoes", "another")
            assert not await source(client, "Travel bag", "owner")


async def test_public_pages_only_skips_apis_and_saved_offers(client, monkeypatch):
    from app import store_search as stores

    await login(client)
    monkeypatch.setattr(stores, "amazon_enabled", lambda: True)
    monkeypatch.setattr(quick_checks, "search_stores", stores.search_stores)
    seen = []

    async def fake_page(client, *args):
        seen.append(args[0])
        return []

    async def forbidden(*args):
        pytest.fail("External shopping API invoked")

    monkeypatch.setattr(stores, "marketplace", fake_page)
    monkeypatch.setattr(stores, "public_amazon", fake_page)
    monkeypatch.setattr(stores, "flipkart", fake_page)
    monkeypatch.setattr(stores, "read_store", forbidden)
    monkeypatch.setattr(stores, "amazon", forbidden)
    query = dict(product="Laptop", budget=1000, currency="INR", public_only=True)
    response = await client.post("/shopping/search", headers=HEADER, json=query)
    assert response.status_code == 200
    assert len(seen) == response.json()["stores_total"] == 4
    assert not response.json()["amazon_enabled"]
    assert not response.json()["offers"]
    response = await client.post(
        "/shopping/search", headers=HEADER, json=query | {"currency": "USD"}
    )
    assert response.status_code == 422


async def test_search_keeps_fast_sources(monkeypatch):
    import asyncio

    from app import store_search as stores

    async def slow(*args):
        await asyncio.sleep(10)

    async def fast(*args):
        return [{"price": "100"}]

    monkeypatch.setattr(stores, "SEARCH_TIMEOUT", 0.05)
    monkeypatch.setattr(stores, "marketplace", slow)
    monkeypatch.setattr(stores, "flipkart", fast)
    monkeypatch.setattr(stores, "public_amazon", slow)
    assert await stores.search_stores("laptop", public_only=True) == (
        [{"price": "100"}],
        1,
    )


async def test_product_identity_and_structured_offers():
    import json

    from app.store_search import DifferentProduct, flipkart_price, matches, shortlist

    assert matches("Logitech M170", "Logitech M 170 mouse")
    assert not matches("Logitech M170", "Logitech M170 Set of 2")
    assert matches("Logitech M170 pack of 2", "Logitech M170 pack 2")
    assert matches("S25+", "Samsung S25 Plus")
    assert not matches("Galaxy S 25", "Galaxy S25+")
    assert not matches("iPhone16", "iPhone 16 Pro")
    assert not matches("iPhone 16 128GB", "iPhone 16e 128GB")
    assert not matches("Pixel 9", "Pixel 9 Pro")
    assert matches("Grey wireless headphones", "Wireless headphone gray")
    assert matches("1.5 litre bottle", "Bottle 1.5L")
    assert not matches("1.5 litre bottle", "Bottle 15L")
    assert not matches("Kindle cover", "Used Kindle cover")
    assert shortlist(
        "Phone",
        {"a": "Phone 128GB black", "b": "Phone 128GB red", "c": "Phone 256GB"},
        2,
    ) == ["c", "b"]
    offer = dict(
        price=100,
        priceCurrency="INR",
        availability="https://schema.org/InStock",
        **{"@type": "Offer"},
    )

    def read(name, offers):
        payload = {"@graph": [{"@type": "Product", "name": name, "offers": offers}]}
        return flipkart_price(
            '<script type="application/ld+json">' + json.dumps(payload) + "</script>",
            "Logitech M170",
            "https://www.flipkart.com/item",
        )

    assert read("Logitech M170", [offer])["price"] == "100"
    assert read("Logitech M170", [offer, offer]) is None
    assert (
        read(
            "Logitech M170",
            offer | {"itemCondition": "https://schema.org/UsedCondition"},
        )
        is None
    )
    with pytest.raises(DifferentProduct):
        read("MURTHY M171", offer)


async def test_whole_page_check_without_creating_monitor(client, db, monkeypatch):
    await login(client)
    monkeypatch.setattr(quick_checks, "check_robots", AsyncMock())
    monkeypatch.setattr(
        quick_checks,
        "fetch",
        AsyncMock(
            side_effect=[
                Document(
                    URL,
                    b'<title>Admissions</title><body><p>Open now</p><a href="/results">Results</a></body>',
                ),
                Document(URL, b'{"seats": 24, "password":"do-not-display"}'),
                Document(URL, b'<html><body><div id="root"></div></body></html>'),
            ]
        ),
    )

    async def check(host):
        return await client.post(
            "/websites/check",
            headers=HEADER,
            json={
                "url": f"https://{host}.example/",
                "authorized": True,
                "condition": {"kind": "text_changed", "include_product": True},
            },
        )

    page = await check("campus")
    assert page.status_code == 200
    assert page.json()["report"]["status"] == "baseline"
    assert "Link count" in page.text and "Open now" in page.text
    data = await check("data")
    assert (
        "Seats" in data.text and "24" in data.text and "do-not-display" not in data.text
    )
    empty = await check("empty")
    assert empty.status_code == 422 and "JavaScript" in empty.text
    assert db.scalar(select(Watch)) is None


async def test_current_search_cards_only_when_no_product_response():
    from app import store_search as stores

    search = """<div data-id="ACCEMV5E7PZZHR52">
        <a title="Logitech M170" href="/logitech-m170/p/itm123?pid=ACCEMV5E7PZZHR52"></a>
        <div class="hZ3P6w">₹749</div><del>₹890</del><div>₹50 cashback</div></div>"""
    amz = """<div data-asin="B123456789" data-component-type="s-search-result">
        <a href="/dp/B123456789"><h2>Logitech M170</h2></a>
        <span class="a-price"><span class="a-offscreen">₹1,299</span></span>
        <span class="a-price a-text-price"><span class="a-offscreen">₹1,500</span></span></div>"""

    def respond(request):
        if request.url.path in ("/search", "/s"):
            return httpx.Response(
                200, text=search if request.url.path == "/search" else amz
            )
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        (fk,) = await stores.flipkart(client, "Logitech M170")
        assert (
            fk["price"] == "749"
            and fk["via"] == "Flipkart search"
            and fk["in_stock"] is None
        )
        assert fk["url"].endswith("?pid=ACCEMV5E7PZZHR52")
        (amazon,) = await stores.public_amazon(client, "Logitech M170")
        assert amazon["price"] == "1299" and amazon["via"] == "Amazon search"
        search = search.replace("?pid=ACC", "?pid=BAD")
        amz = amz.replace("₹1,299", "₹1,299 per month")
        assert (await stores.flipkart(client, "Logitech M170"))[0]["price"] is None
        assert (await stores.public_amazon(client, "Logitech M170"))[0]["price"] is None
        search = search.replace("?pid=BAD", "?pid=ACC").replace("cashback", "Sold out")
        assert (await stores.flipkart(client, "Logitech M170"))[0]["price"] is None
