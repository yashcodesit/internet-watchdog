"""Authenticated one-off checks. No subscription or notification side effects."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert

from app.adapters.base import ParseError
from app.adapters.html import PublicPageAdapter
from app.auth import CurrentUser
from app.changes import describe, page_report
from app.database import Database, settings
from app.evaluator.conditions import (
    Condition,
    KeywordAppears,
    NoticeRule,
    NumericThreshold,
    TextChanged,
)
from app.evaluator.matching import (
    Outcome,
    contains_keyword,
    evaluate_items,
    item_key,
    matches_notice,
)
from app.fetcher import FetchError, fetch
from app.models import HostLimit, Job, Source, WatchState
from app.monitor import Snapshot
from app.prices import catalog, direct_offer, ranked, record_price
from app.schemas.observation import CheckContext, FailedCheck, Item, Text
from app.security.passwords import AttemptLimiter
from app.store_search import STORES, amazon_enabled, matches, search_stores
from app.watches import (
    OwnedWatch,
    WebsiteDraft,
    _info,
    _public_source,
    _source_id,
    preview_website,
)
from app.websites import check_robots, website_url
from app.worker.checks import ADAPTERS, fetch_result, retry_deadline
from app.worker.scheduler import host_key

router = APIRouter(tags=["quick checks"])
_limits = AttemptLimiter()


class PageCheck(WebsiteDraft):
    condition: KeywordAppears | NumericThreshold | TextChanged = Field(
        discriminator="kind"
    )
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


def _verification(
    rule: Condition, items: tuple[Item, ...], prior: tuple[Item, ...]
) -> str:
    if isinstance(rule, (KeywordAppears, NoticeRule)):
        # A manual lookup asks about current presence, even on the first visit.
        for item in items:
            found = (
                contains_keyword(rule, item)
                if isinstance(rule, KeywordAppears)
                else matches_notice(rule, item)
            )
            if found:
                label = (
                    "Keyword found"
                    if isinstance(rule, KeywordAppears)
                    else "Matching notice found"
                )
                return f"{label} · {item.title[:150]}" if item.title else label
        return (
            "Keyword not found"
            if isinstance(rule, KeywordAppears)
            else "No matching notice found"
        )

    outcomes = evaluate_items(rule, items, prior)
    if isinstance(rule, TextChanged):
        if not prior:
            return (
                "Page checked. Waiting for the first scheduled check to compare text."
            )
        if Outcome.MATCH in outcomes:
            previous = {item_key(item): item for item in prior}
            updates = [
                line
                for item, outcome in zip(items, outcomes)
                if outcome == Outcome.MATCH
                for line in describe(
                    previous[item_key(item)], item, rule.include_product
                )
            ]
            return "\n".join(updates[:8]) or "Website updated."
        if outcomes and all(o == Outcome.NO_MATCH for o in outcomes):
            return "No changes since the last scheduled comparison."
        return "Couldn’t reliably compare the text with the saved version."

    if len(items) != 1:
        return "Couldn’t identify a single product."
    item = items[0]
    facts = []
    if item.value is not None:
        facts.append(f"{item.currency or ''} {item.value}".strip())
    if item.in_stock is not None:
        facts.append("In stock" if item.in_stock else "Out of stock")
    if outcomes[0] == Outcome.UNKNOWN:
        facts.append("Couldn’t verify the saved condition")
    else:
        facts.append(
            "Condition met" if outcomes[0] == Outcome.MATCH else "Condition not met"
        )
    return " · ".join(facts)


@router.post("/watches/{watch_id}/check")
def check_now(watch: OwnedWatch, db: Database):
    source_id = _source_id(db, watch)
    source = db.get(Source, source_id)
    info = _public_source(source)
    job = db.get(Job, source_id)
    if not info or (job and job.status == "failed"):
        raise HTTPException(409, "This source is unavailable.")
    now = datetime.now(UTC)
    if job and (job.status == "running" or (job.retry_until and job.retry_until > now)):
        raise HTTPException(
            409, "A check or retry is pending. Refresh details shortly."
        )
    if not _limits.allow(f"page:{watch.user_id}", 10):
        raise HTTPException(429, "Too many checks. Try again later.")
    rule = _info(watch, source_id).condition
    prior = ()
    entries = ()
    if isinstance(rule, TextChanged):
        state = db.get(WatchState, (watch.id, source_id))
        if state and state.baseline:
            entries = Snapshot.model_validate(state.baseline).items
            prior = tuple(b.item for b in entries)
    url = info.canonical_url
    custom = source.custom
    context = CheckContext(source_id=source_id, source_url=url, fetched_at=now)
    _reserve(db, url)
    result = asyncio.run(fetch_result(context, ADAPTERS[info.adapter](), custom))
    checked_at = datetime.now(UTC)
    if isinstance(result.check, FailedCheck):
        deadline = retry_deadline(result.retry_after, checked_at)
        if deadline and result.error in {"http_429", "http_503"}:
            db.execute(
                update(HostLimit)
                .where(HostLimit.hostname == host_key(httpx.URL(url)))
                .values(
                    next_allowed_at=func.greatest(HostLimit.next_allowed_at, deadline)
                )
            )
            db.commit()
        raise HTTPException(
            422, "Couldn’t read this source right now. Try again later."
        )
    report = {}
    if custom and isinstance(rule, TextChanged):
        report["report"] = page_report(
            entries[0] if entries else None,
            result.check.items[0],
            evaluate_items(rule, result.check.items, prior)[0],
            rule.include_product,
        )
    return {
        **report,
        "checked_at": checked_at,
        "message": _verification(rule, result.check.items, prior),
    }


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
        items = PublicPageAdapter().parse(doc.body, source_url=HttpUrl(url))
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
        raise HTTPException(
            422,
            "No readable HTML or public JSON found. The page may require JavaScript or sign-in.",
        )
    item = items[0]
    rule = draft.condition
    result = {"url": url, "title": (item.title or "")[:180]}
    if isinstance(rule, TextChanged):
        return result | {
            "checked_at": datetime.now(UTC),
            "report": page_report(None, item, Outcome.BASELINE, rule.include_product),
        }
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
    history = record_price(db, user.id, item.currency, direct_offer(url, item))
    db.commit()
    return result | {
        "history": history,
        "matched": None if outcome == Outcome.UNKNOWN else outcome == Outcome.MATCH,
        "price": str(item.value),
        "currency": item.currency,
        "in_stock": item.in_stock,
    }


class ShoppingQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: Text = Field(max_length=140)
    public_only: bool = False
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
            link = HttpUrl(row.get("link") or row.get("product_link"))
            google = {"google.com", "google.co.in", "google.co.uk"}
            direct = not any(
                link.host == domain or link.host.endswith("." + domain)
                for domain in google
            )
            if direct:
                website_url(str(link))
            elif (
                link.scheme != "https"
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
            if not price.is_finite() or not 0 < price < 10**15:
                continue
        except (ValueError, ArithmeticError, HTTPException):
            continue
        if (
            isinstance(row.get("title"), str)
            and isinstance(row.get("source"), str)
            and matches(query.product, row["title"])
        ):
            results.append(
                {
                    "title": row["title"][:180],
                    "store": row["source"][:100],
                    "direct": direct,
                    "product_id": str(row.get("product_id") or "")[:150],
                    "url": str(link),
                    "price": str(price),
                }
            )
    return ranked(results, query.budget)


@router.post("/shopping/search")
def shopping(query: ShoppingQuery, user: CurrentUser, db: Database):
    if "://" in query.product:
        raise HTTPException(422, "Use the store link field for URLs.")
    if query.public_only and query.currency != "INR":
        raise HTTPException(
            422,
            "Public page search currently supports INR. Compare store links for other currencies.",
        )
    key = settings.serpapi_key
    owner = user.id
    has_key = bool(key and key.get_secret_value())
    if not has_key and query.currency != "INR":
        return {"configured": False, "offers": catalog(db, owner, query, [])}
    if not _limits.allow(f"shopping:{user.id}", 3) or not _limits.allow("shopping", 12):
        raise HTTPException(429, "Search limit reached.")
    db.rollback()
    if query.currency == "INR":
        fresh, checked = asyncio.run(
            search_stores(query.product, owner, public_only=query.public_only)
        )
        return {
            "configured": True,
            "unavailable": not checked,
            "stores_checked": checked,
            "stores_total": 4 if query.public_only else len(STORES) + 4,
            "product_links": [o for o in fresh if o["price"] is None],
            "amazon_enabled": not query.public_only and amazon_enabled(),
            "offers": catalog(
                db, owner, query, [o for o in fresh if o["price"] is not None]
            ),
        }
    country = {"INR": "in", "USD": "us", "GBP": "gb"}[query.currency]
    try:
        with httpx.Client(
            timeout=12, trust_env=False, follow_redirects=False
        ) as client:
            response = client.get(
                "https://serpapi.com/search.json",
                params={
                    "engine": "google_shopping",
                    "no_cache": "true",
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
        return {
            "configured": True,
            "unavailable": True,
            "offers": catalog(db, owner, query, []),
        }
    return {
        "configured": True,
        "offers": catalog(db, owner, query, offers(data, query)),
    }
