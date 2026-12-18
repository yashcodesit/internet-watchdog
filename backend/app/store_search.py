"""Query fixed Indian WooCommerce Store API endpoints at search time."""

import asyncio
import html
import json
import re
from datetime import UTC, datetime
from decimal import Decimal

import httpx
from fastapi import HTTPException

from app.websites import website_url

STORES = (
    "maxstores.in",
    "sevensense.in",
    "www.designinfo.in",
    "neuralsystemsindia.com",
)
ACCESSORIES = {
    "case",
    "cover",
    "guard",
    "charger",
    "screen",
    "protector",
    "glass",
    "cable",
    "skin",
    "replacement",
    "adapter",
    "refurbished",
    "renewed",
    "used",
}


def tokens(value):
    return set(
        re.findall(r"[^\W_]+", re.sub(r"(\d)\s+(gb|tb)\b", r"\1\2", value.casefold()))
    )


def matches(product, title):
    wanted, actual = tokens(product), tokens(title)
    if not wanted or not wanted <= actual:
        return False
    if (actual & ACCESSORIES) - wanted and not (wanted & ACCESSORIES):
        return False
    if re.search(r"\bs\d{2}\b", product, re.I):
        for name in ("ultra", "plus", "fe"):
            if (name in actual) != (name in wanted):
                return False
        if ("+" in product) != ("+" in title):
            return False
    return True


def listing(host, product, row):
    if (
        not isinstance(row, dict)
        or row.get("is_in_stock") is not True
        or row.get("is_purchasable") is not True
    ):
        return None
    prices = row.get("prices")
    if (
        not isinstance(prices, dict)
        or prices.get("currency_code") != "INR"
        or prices.get("price_range")
    ):
        return None
    digits = prices.get("currency_minor_unit")
    raw = prices.get("price")
    if (
        type(digits) is not int
        or digits not in (0, 1, 2)
        or not isinstance(raw, str)
        or not re.fullmatch(r"[0-9]{1,15}", raw)
    ):
        return None
    price = Decimal(raw).scaleb(-digits)
    if (
        price <= 0
        or not isinstance(row.get("name"), str)
        or not isinstance(row.get("permalink"), str)
    ):
        return None
    title = " ".join(html.unescape(row["name"]).split())[:180]
    if not matches(product, title):
        return None
    try:
        url = website_url(row["permalink"])
    except HTTPException:
        return None
    if not url.startswith(f"https://{host}/"):
        return None
    return dict(
        title=title,
        url=url,
        store=host,
        direct=True,
        price=str(price),
        in_stock=True,
        checked_at=datetime.now(UTC).isoformat(),
    )


async def read_store(client, host, product):
    term = re.sub(r"\bsamsung\s+(?=s\d{2}\b)", "Samsung Galaxy ", product, flags=re.I)
    # Search across storage options, then enforce requested capacity in matches.
    if re.search(r"\b[a-z]+\d+\b", term, re.I):
        term = re.sub(r"\b\d+\s*(gb|tb)\b", "", term, flags=re.I).strip()
    try:
        async with asyncio.timeout(9):
            async with client.stream(
                "GET",
                f"https://{host}/wp-json/wc/store/v1/products",
                params={
                    "search": term,
                    "per_page": 40,
                    "_fields": "name,permalink,prices,is_in_stock,is_purchasable",
                },
            ) as response:
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 2_000_000:
                        return None
                    body.extend(chunk)
        rows = json.loads(body)
        if isinstance(rows, list):
            return [item for row in rows if (item := listing(host, product, row))]
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        pass
    return None


async def search_stores(product):
    async with httpx.AsyncClient(
        trust_env=False, timeout=7, headers={"User-Agent": "Internet-Watchdog/1.0"}
    ) as client:
        groups = await asyncio.gather(
            *(read_store(client, host, product) for host in STORES)
        )
    return [offer for group in groups if group for offer in group], sum(
        g is not None for g in groups
    )
