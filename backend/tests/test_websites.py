from unittest.mock import AsyncMock

import pytest
from pydantic import HttpUrl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import websites
from app.adapters.html import HtmlAdapter
from app.fetcher import Document, FetchError
from app.models import EventRecord, Source, Watch
from app.worker import checks
from app.worker.runner import run_once
from app.worker.scheduler import sync_schedule

URL = "https://shop.example/item"
OFFER = b"""<script type="application/ld+json">{"@type":"Product","offers":{
"@type":"Offer","price":"499.50","priceCurrency":"INR",
"availability":"https://schema.org/InStock"}}</script>"""
BODY = b"<body>Example product</body>"


def test_no_guessing_from_ambiguous_prices():
    for markup in [
        BODY,
        OFFER + OFFER + BODY,
        OFFER.replace(b"Offer", b"AggregateOffer") + BODY,
    ]:
        (item,) = HtmlAdapter().parse(markup, source_url=HttpUrl(URL))
        assert item.value is None and item.in_stock is None


@pytest.mark.anyio
async def test_robots_deny(monkeypatch):
    sku = "https://www.croma.com/phone/p/123"
    assert websites._product_excluded(sku, "disallow: /*/p/*")
    assert websites._product_excluded(sku, "disallow: /*123$")
    assert not websites._product_excluded(sku, "disallow: */list/*")
    assert websites._product_excluded(URL, "disallow: */list/*")
    for content in (
        b"User-agent: *\nDisallow: /item",
        b"<html>Sign in",
        b"User-agent: *\nCrawl-delay: 30",
    ):
        monkeypatch.setattr(
            websites, "fetch", AsyncMock(return_value=Document(URL, content))
        )
        with pytest.raises(FetchError):
            await websites.check_robots(URL)


@pytest.mark.anyio
async def test_custom_product_alert(isolated, watches, monkeypatch):
    source_id, first, second = watches
    with Session(isolated) as db, db.begin():
        source = db.get(Source, source_id)
        source.canonical_url = URL
        source.access_policy = {
            "custom_website": True,
            "authorized": True,
            "reviewed": False,
        }
        for watch_id, rule in [
            (
                first,
                dict(
                    kind="numeric_threshold",
                    operator="lt",
                    threshold="500",
                    currency="INR",
                ),
            ),
            (second, dict(kind="stock", in_stock=True)),
        ]:
            watch = db.get(Watch, watch_id)
            watch.alert_policy = {"alert_initial": True}
            watch.condition_json = rule
        sync_schedule(db, source_id)
    robots = "https://shop.example/robots.txt"
    policy = AsyncMock(return_value=Document(robots, b"User-agent: *\nAllow: /"))
    page = AsyncMock(return_value=Document(URL, OFFER + BODY))
    monkeypatch.setattr(websites, "fetch", policy)
    monkeypatch.setattr(checks, "fetch", page)
    assert await run_once(isolated)
    policy.assert_awaited_once_with(
        robots, allowed_urls=frozenset({robots}), follow_redirects=False
    )
    page.assert_awaited_once_with(
        URL, allowed_urls=frozenset({URL}), follow_redirects=False
    )
    with Session(isolated) as db:
        assert set(db.scalars(select(EventRecord.watch_id))) == {first, second}
