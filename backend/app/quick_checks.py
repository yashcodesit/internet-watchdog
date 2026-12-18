"""Authenticated one-off checks. No subscription or notification side effects."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from app.adapters.base import ParseError
from app.adapters.html import HtmlAdapter
from app.auth import CurrentUser
from app.database import Database, settings
from app.evaluator.conditions import KeywordAppears, NumericThreshold
from app.evaluator.matching import Outcome, contains_keyword, evaluate_items
from app.fetcher import FetchError, fetch
from app.models import HostLimit
from app.schemas.observation import Text
from app.security.passwords import AttemptLimiter
from app.watches import WebsiteDraft, preview_website
from app.websites import check_robots
from app.worker.scheduler import host_key

router = APIRouter(tags=["quick checks"])
_limits = AttemptLimiter()


class PageCheck(WebsiteDraft):
    condition: KeywordAppears | NumericThreshold = Field(discriminator="kind")
    interval_seconds: Literal[900] = 900


def _reserve(db: Database, url: str) -> None:
    host = host_key(httpx.URL(url))
    now = func.clock_timestamp()
    until = now + timedelta(seconds=35)
    reserved = db.scalar(
        insert(HostLimit)
        .values(hostname=host, next_allowed_at=until)
        .on_conflict_do_update(
            index_elements=[HostLimit.hostname],
            set_={"next_allowed_at": until},
            where=HostLimit.next_allowed_at <= now,
        )
        .returning(HostLimit.hostname)
    )
    if not reserved:
        raise HTTPException(429, "This host was just checked. Try again later.")
    db.commit()


@router.post("/websites/check")
def inspect_page(draft: PageCheck, user: CurrentUser, db: Database):
    preview_website(draft, user, db)
    if not _limits.allow(f"page:{user.id}", 10):
        raise HTTPException(429, "Too many checks.")
    url = draft.url
    _reserve(db, url)

    async def download():
        await check_robots(url)
        return await fetch(url, allowed_urls=frozenset({url}), follow_redirects=False)

    try:
        doc = asyncio.run(download())
        items = HtmlAdapter().parse(doc.body, source_url=HttpUrl(url))
    except FetchError as exc:
        reason = {
            "blocked": "Site access rules prevent this check.",
            "redirect": "Paste the final page URL after redirects.",
            "timeout": "The site took too long to respond.",
        }.get(exc.code, "Could not read this public page.")
        raise HTTPException(422, reason) from None
    except (ParseError, ValueError):
        items = ()
    if not items:
        raise HTTPException(422, "No readable static HTML found.")
    item = items[0]
    rule = draft.condition
    result = {"url": url, "title": (item.title or "")[:180]}
    if isinstance(rule, KeywordAppears):
        return result | {"matched": contains_keyword(rule, item)}
    if item.value is None:
        raise HTTPException(422, "No single structured product offer found.")
    if item.currency != rule.currency:
        raise HTTPException(
            422,
            f"Found {item.currency} {item.value}. Choose the same currency to compare.",
        )
    (outcome,) = evaluate_items(rule, (item,), ())
    return result | {
        "matched": None if outcome == Outcome.UNKNOWN else outcome == Outcome.MATCH,
        "price": str(item.value),
        "currency": item.currency,
        "in_stock": item.in_stock,
    }


class ShoppingQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: Text = Field(max_length=140)
    currency: Literal["INR", "USD", "GBP"]
    budget: Decimal = Field(gt=0, max_digits=15, decimal_places=2)


def offers(data: dict, query: ShoppingQuery) -> list[dict]:
    results = []
    rows = data.get("shopping_results")
    if not isinstance(rows, list):
        return []
    for row in rows[:60]:
        if not isinstance(row, dict):
            continue
        try:
            link = HttpUrl(row.get("product_link"))
            if (
                link.scheme != "https"
                or link.host
                not in {"www.google.com", "www.google.co.in", "www.google.co.uk"}
                or link.username
                or link.password
                or link.port != 443
                or link.path != "/search"
            ):
                continue
            symbol = {"INR": "₹", "USD": "$", "GBP": "£"}[query.currency]
            if not str(row.get("price", "")).startswith(symbol):
                continue
            price = Decimal(str(row.get("extracted_price")))
            if not price.is_finite() or not 0 < price <= query.budget:
                continue
        except (ValueError, ArithmeticError):
            continue
        if isinstance(row.get("title"), str) and isinstance(row.get("source"), str):
            results.append(
                {
                    "title": row["title"][:180],
                    "store": row["source"][:100],
                    "url": str(link),
                    "price": str(price),
                }
            )
    return sorted(results, key=lambda r: Decimal(r["price"]))[:10]


@router.post("/shopping/search")
def shopping(query: ShoppingQuery, user: CurrentUser, db: Database):
    if "://" in query.product:
        raise HTTPException(422, "Use the store link field for URLs.")
    key = settings.serpapi_key
    if not key or not key.get_secret_value():
        return {"configured": False, "offers": []}
    if not _limits.allow(f"shopping:{user.id}", 3) or not _limits.allow("shopping", 12):
        raise HTTPException(429, "Search limit reached.")
    db.rollback()
    country = {"INR": "in", "USD": "us", "GBP": "gb"}[query.currency]
    try:
        with httpx.Client(
            timeout=12, trust_env=False, follow_redirects=False
        ) as client:
            response = client.get(
                "https://serpapi.com/search.json",
                params={
                    "engine": "google_shopping",
                    "gl": country,
                    "hl": "en",
                    "q": query.product,
                    "api_key": key.get_secret_value(),
                },
            )
            data = response.raise_for_status().json()
            if not isinstance(data, dict) or data.get("error"):
                raise ValueError
    except (httpx.HTTPError, ValueError):
        raise HTTPException(
            422, "Shopping search is unavailable. Try the browser search."
        ) from None
    return {"configured": True, "offers": offers(data, query)}
