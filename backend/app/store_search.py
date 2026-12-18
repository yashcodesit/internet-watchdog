"""Query Indian store APIs, Croma product pages and Smartprix seller offers."""

import asyncio
import gzip
import html
import io
import json
import re
import zlib
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic

import httpx
from bs4 import BeautifulSoup
from fastapi import HTTPException

from app.adapters.html import croma_json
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
        if bool(re.search(r"s\d{2}\+", product, re.I)) != bool(
            re.search(r"s\d{2}\+", title, re.I)
        ):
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


# Only public product URLs are cached. Each search fetches fresh price pages.
SMART = "https://www.smartprix.com"
CROMA = "https://www.croma.com"
# Some Croma sitemap entries have a family code rather than a sellable SKU.
CROMA_SKUS = (
    "samsung-galaxy-s24-5g-8gb-ram-128gb-onyx-black-/p/303815",
    "samsung-galaxy-s24-5g-8gb-ram-256gb-onyx-black-/p/303849",
    "samsung-galaxy-s25-5g-12gb-ram-256gb-mint-/p/313343",
    "samsung-galaxy-s26-5g-12gb-ram-256gb-black-/p/327224",
    "apple-iphone-16-128gb-black-/p/324488",
    "apple-iphone-17-256gb-mist-blue-/p/324462",
)
CATEGORIES = (
    (
        r"laptop|macbook|vivobook|thinkpad|ideapad|chromebook",
        "laptops",
        "computers-tablets/c/3",
    ),
    (r"\btv\b|television|bravia", "tvs", "televisions-accessories/c/997"),
    (
        r"earbuds|airpods|headphones|neckband|buds|earphones",
        "mobile_headphones",
        "audio-video/c/292",
    ),
    (r"watch", "smartwatches", "phones-wearables/c/1"),
    (r"tablet|ipad|\btab\b", "tablets", "computers-tablets/c/3"),
    (r"refrigerator|fridge", "refrigerators", "home-appliances/c/5"),
    (r"washing machine", "washing_machines", "home-appliances/c/5"),
    (r"monitor", "monitors", "computers-tablets/c/3"),
)
_indexes = {}


async def download(client, url, limit):
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        data = bytearray()
        async for chunk in response.aiter_bytes():
            if len(data) + len(chunk) > limit:
                raise ValueError("Oversized source")
            data.extend(chunk)
    return bytes(data)


async def index(client, base, category):
    url = (
        f"{base}/sitemaps/in/{category}.xml"
        if base == SMART
        else f"{base}/sitemaps/{category}.gz"
    )
    cached = _indexes.get(url)
    if cached and cached[0] > monotonic():
        return cached[1]
    data = await download(client, url, 12_000_000)
    if data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as zipped:
            data = zipped.read(12_000_001)
        if len(data) > 12_000_000:
            raise ValueError
    pattern = (
        rf"{SMART}/{category}/[a-zA-Z0-9_-]+"
        if base == SMART
        else rf"{CROMA}/[a-zA-Z0-9_-]+/p/\d+"
    )
    urls = [
        u
        for u in re.findall(r"<loc>([^<]+)</loc>", data.decode())
        if u.startswith(base + "/") and re.fullmatch(pattern, u)
    ]
    if not urls:
        raise ValueError
    _indexes[url] = (monotonic() + 21600, urls)
    return urls


def parse_prices(base, url, product, data):
    soup = BeautifulSoup(data, "lxml")
    now = datetime.now(UTC).isoformat()
    if base == CROMA:
        for tag in soup.select('script[type="application/ld+json"]'):
            try:
                obj = croma_json(tag.get_text())
            except ValueError:
                continue
            if not isinstance(obj, dict) or obj.get("@type") != "Product":
                continue
            title = obj.get("name")
            offer = obj.get("offers")
            if (
                not isinstance(title, str)
                or not matches(product, title)
                or not isinstance(offer, dict)
            ):
                continue
            raw = str(offer.get("price"))
            availability = str(offer.get("availability", "")).split("/")[-1]
            if (
                offer.get("priceCurrency") == "INR"
                and re.fullmatch(r"\d{1,12}(?:\.\d{1,2})?", raw)
                and Decimal(raw) > 0
                and availability in ("", "InStock")
            ):
                return [
                    dict(
                        title=title[:180],
                        store="Croma",
                        price=raw,
                        url=url,
                        direct=True,
                        checked_at=now,
                        in_stock=True if availability else None,
                    )
                ]
        return []
    if not soup.h1:
        return []
    title = soup.h1.get_text(" ", strip=True)
    variant = soup.select_one(".active a.clamp-2")
    if variant and "gb" not in title.lower():
        title += " · " + variant.get_text(" ", strip=True)
    if not matches(product, title):
        return []
    results = []
    for row in soup.select(".sm-pc-item"):
        logo = row.select_one("a.logo img[alt]")
        price = row.select_one(".price")
        link = row.select_one("a.btn[href]")
        if (
            not logo
            or not price
            or not link
            or re.search(
                "out of stock|unavailable|sold out", row.get_text(" ", strip=True), re.I
            )
        ):
            continue
        href = link["href"]
        raw = price.get_text(strip=True).replace(",", "")
        if not re.fullmatch(
            r"https://l\.smartprix\.com/l\?k=[A-Za-z0-9._~%-]{5,1900}", href
        ) or not re.fullmatch(r"₹\s*[1-9]\d{0,11}", raw):
            continue
        name = logo["alt"].strip().title()
        if not name:
            continue
        results.append(
            dict(
                title=title[:180],
                url=href,
                store=name[:100],
                price=raw[1:].strip(),
                direct=False,
                product_id=url,
                via="Smartprix",
                checked_at=now,
            )
        )
    return results


async def marketplace(client, base, product):
    smart, croma = next(
        ((s, c) for pattern, s, c in CATEGORIES if re.search(pattern, product, re.I)),
        ("mobiles", "phones-wearables/c/1"),
    )
    urls = [CROMA + "/" + path for path in CROMA_SKUS] if base == CROMA else []
    errors = (
        zlib.error,
        ValueError,
        OSError,
        EOFError,
        httpx.HTTPError,
        TimeoutError,
        RecursionError,
    )
    try:
        async with asyncio.timeout(7):
            urls.extend(await index(client, base, smart if base == SMART else croma))
    except errors:
        if base == SMART or not any(
            matches(product, url.split("/")[-3]) for url in urls
        ):
            return None
    # Storage in a family slug can differ from the variant displayed on the page.
    # Verify the actual model and capacity against the page title before returning it.
    term = re.sub(r"\b\d+\s*(gb|tb)\b", "", product, flags=re.I).strip()
    wanted = tokens(term)
    if not wanted:
        return []
    candidates = []
    for url in dict.fromkeys(urls):
        slug = (
            url.split("/")[-3]
            if base == CROMA
            else url.rsplit("-", 1)[0].split("/")[-1]
        )
        if not all(t in slug.lower() for t in wanted) or not matches(term, slug):
            continue
        candidates.append((not matches(product, slug), len(slug), url))

    async def page(url):
        try:
            async with asyncio.timeout(7):
                data = await download(client, url, 2_000_000)
            return parse_prices(base, url, product, data)
        except errors:
            return None

    try:
        async with asyncio.timeout(8):
            groups = await asyncio.gather(
                *(page(u) for _, _, u in sorted(candidates)[:3])
            )
    except TimeoutError:
        return None
    if groups and all(g is None for g in groups):
        return None
    return [item for group in groups if group for item in group]


async def search_stores(product):
    async with httpx.AsyncClient(
        trust_env=False, timeout=7, headers={"User-Agent": "Internet-Watchdog/1.0"}
    ) as client:
        groups = await asyncio.gather(
            *(read_store(client, host, product) for host in STORES),
            marketplace(client, SMART, product),
            marketplace(client, CROMA, product),
        )
    return [offer for group in groups if group for offer in group], sum(
        g is not None for g in groups
    )
