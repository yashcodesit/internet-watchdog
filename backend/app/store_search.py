"""Query Indian store APIs, Croma product pages and Smartprix seller offers."""

import asyncio
import gzip
import html
import io
import json
import re
import zlib
from collections import OrderedDict
from datetime import UTC, datetime
from decimal import Decimal
from threading import Lock
from time import monotonic
from unicodedata import normalize

import httpx
from bs4 import BeautifulSoup, SoupStrainer
from fastapi import HTTPException

from app.adapters.html import croma_json
from app.database import settings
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
    "sleeve",
    "sleeves",
    "covers",
    "cases",
    "pouch",
    "keyboard",
    "stand",
    "holder",
    "strap",
    "guards",
    "skins",
}


def tokens(value):
    # Match punctuation and spacing variations without matching 170 to 1700.
    value = normalize("NFKC", value).casefold()
    value = re.sub(
        r"(?<=\d)\s*[- ]?\s*(gb|tb|mb|mah|ml|kg|hz|cm|mm|inch|litres?|liters?)\b",
        r"\1",
        value,
    )
    words = re.findall(r"[^\W_]+", value)
    return set(words)


def model_parts(value):
    return re.findall(
        r"[a-z]+|[0-9]+|[^\W_a-z0-9]+", normalize("NFKC", value).casefold()
    )


def matches(product, title):
    wanted, actual = tokens(product), tokens(title)
    if not wanted:
        return False
    if not wanted <= actual:
        # e.g. WH-1000XM5, WH1000XM5 and WH 1000 XM5.
        parts = model_parts(title)
        for word in wanted - actual:
            elements = model_parts(word)
            if not any(
                parts[i : i + len(elements)] == elements for i in range(len(parts))
            ):
                return False
    # A requested accessory is a valid product. Reject unrelated add-ons
    # marketed "for" a model, while allowing e.g. headphones with a case.
    if not wanted & ACCESSORIES:
        if {"refurbished", "renewed", "used"} & actual:
            return False
        head = re.split(r"\b(?:with|includes?)\b|\|", title, maxsplit=1, flags=re.I)[0]
        if (
            {
                "sleeve",
                "sleeves",
                "cover",
                "covers",
                "case",
                "cases",
                "protector",
                "pouch",
            }
            & actual
        ) and not re.search(r"\bwith\b", title, re.I):
            return False
        if (
            tokens(head) & (ACCESSORIES - {"screen", "glass", "adapter"})
        ) and re.search(
            r"\b(?:for|compatible|cases?|covers?|protector|replacement|guards?|skins?|cable|sleeves?|pouch|strap|holder)\b",
            head,
            re.I,
        ):
            return False
    if re.search(r"\bs\d{2}\b|\biphone\s*\d+", product, re.I):
        for name in ("ultra", "plus", "fe", "pro", "max", "mini"):
            if (name in actual) != (name in wanted):
                return False
        if bool(re.search(r"s\d{2}\+", product, re.I)) != bool(
            re.search(r"s\d{2}\+", title, re.I)
        ):
            return False
    return True


# Only public listing identities are retained between searches. Always
# retrieve a new price, including on refresh after a catalogue outage.
_known = OrderedDict()
_lock = Lock()


def remembered(owner, store, product, discovered):
    if owner is None:
        return discovered
    key = (owner, store, tuple(sorted(tokens(product))))
    now = monotonic()
    with _lock:
        expires, previous = _known.pop(key, (0, {}))
        if expires <= now:
            previous = {}
        combined = dict(discovered)
        for identifier, title in previous.items():
            if matches(product, title):
                combined.setdefault(identifier, title)
        if combined:
            _known[key] = (
                now + 86400 if discovered else expires,
                dict(list(combined.items())[:8]),
            )
            if len(_known) > 512:
                _known.popitem(last=False)
        return combined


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
        r"laptop|macbook|vivobook|thinkpad|ideapad|chromebook|mouse|keyboard|printer|\bssd\b|pendrive|webcam|router|logitech",
        "laptops",
        "computers-tablets/c/3",
    ),
    (r"\btv\b|television|bravia", "tvs", "televisions-accessories/c/997"),
    (
        r"earbuds|airpods|headphones?|neckband|buds|earphones?|speaker|soundbar|headset|wh-?1000",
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
        if not name or re.search("amazon|flipkart", name, re.I):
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
    model_terms = model_parts(term)
    candidates = []
    for url in dict.fromkeys(urls):
        slug = (
            url.split("/")[-3]
            if base == CROMA
            else url.rsplit("-", 1)[0].split("/")[-1]
        )
        if not all(t in slug.lower() for t in model_terms) or not matches(term, slug):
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


FLIPKART = "https://www.flipkart.com"
# Additional known SKU paths when the catalogue omits a variant. Prices and
# availability must still come from each corresponding product page.
FLIPKART_PATHS = (
    "/samsung-galaxy-s24-5g-snapdragon-onyx-black-128-gb/p/itm3469a7107606f",
    "/samsung-galaxy-s24-5g-snapdragon-onyx-black-256-gb/p/itm0eb31619428e4",
)


def direct_offer(store, title, url, amount):
    if not re.fullmatch(r"[1-9]\d{0,11}(?:\.\d{1,2})?", str(amount)):
        return None
    return dict(
        store=store,
        title=title[:180],
        url=url,
        price=str(amount),
        direct=True,
        in_stock=True,
        checked_at=datetime.now(UTC).isoformat(),
    )


class DifferentProduct(ValueError):
    """The requested product does not match the product page."""


def flipkart_price(data, product, url):
    soup = BeautifulSoup(
        data, "lxml", parse_only=SoupStrainer("script", type="application/ld+json")
    )
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(tag.get_text(), parse_float=Decimal)
        except ValueError:
            continue
        for row in payload if isinstance(payload, list) else [payload]:
            if not isinstance(row, dict) or row.get("@type") != "Product":
                continue
            title = row.get("name")
            offer = row.get("offers")
            if isinstance(title, str) and not matches(product, title):
                raise DifferentProduct
            if not isinstance(title, str) or not isinstance(offer, dict):
                continue
            if (
                offer.get("@type") == "Offer"
                and offer.get("priceCurrency") == "INR"
                and offer.get("availability")
                in ("https://schema.org/InStock", "http://schema.org/InStock")
            ):
                return direct_offer("Flipkart", title, url, offer.get("price"))
    return None


async def flipkart(client, product, owner=None):
    query = product
    failures = (httpx.HTTPError, TimeoutError, ValueError, RecursionError)
    found = {}
    try:
        async with asyncio.timeout(7):
            data = await download(
                client, httpx.URL(FLIPKART + "/search", params={"q": query}), 4_000_000
            )
        soup = BeautifulSoup(data, "lxml", parse_only=SoupStrainer("a", href=True))
        for a in soup.select('a[href*="/p/itm"]'):
            path = a["href"].partition("?")[0].removeprefix(FLIPKART)
            if not re.fullmatch(r"/[a-zA-Z0-9_-]+/p/itm[a-zA-Z0-9]+", path):
                continue
            slug = path.split("/")[1].replace("-", " ")
            name = a.get("title") or (a.img.get("alt") if a.img else None) or slug
            if matches(product, name):
                found[path] = name[:180]
            elif (
                name != slug
                and not (tokens(name) & ACCESSORIES)
                and matches(product, slug)
            ):
                found.setdefault(path, slug[:180])
    except failures:
        pass
    paths = remembered(owner, "Flipkart", product, found)
    for path in FLIPKART_PATHS:
        title = path.split("/")[1].replace("-", " ")
        if matches(product, title):
            paths.setdefault(path, title)
    if not paths:
        return None
    variants = {}
    for path in paths:
        capacity = re.search(r"(\d+)-?(gb|tb)\b", path, re.I)
        variants.setdefault(capacity.group(0) if capacity else "", path)
    selected = list(dict.fromkeys([*variants.values(), *paths]))[:3]

    async def read(path):
        url = FLIPKART + path
        try:
            async with asyncio.timeout(7):
                data = await download(client, url, 4_000_000)
            offer = flipkart_price(data, product, url)
            if offer:
                return offer
        except DifferentProduct:
            return None
        except failures:
            pass
        return dict(
            store="Flipkart", title=paths[path], url=url, direct=True, price=None
        )

    return [row for row in await asyncio.gather(*(read(p) for p in selected)) if row]


def amazon_enabled():
    return bool(
        settings.amazon_tracking_approved
        and settings.amazon_client_id
        and settings.amazon_client_secret
        and settings.amazon_partner_tag
    )


def amazon_prices(data, product):
    result = []
    for item in data["searchResult"]["items"][:10]:
        try:
            title = item["itemInfo"]["title"]["displayValue"]
            url = item["detailPageURL"]
            asin = item.get("asin") or item.get("ASIN")
            if not (
                isinstance(title, str)
                and matches(product, title)
                and re.fullmatch("[A-Z0-9]{10}", asin)
                and re.fullmatch(
                    r"https://www\.amazon\.in/(?:[A-Za-z0-9_-]+/)?dp/"
                    + asin
                    + r"/?(?:\?[^#\\\s]*)?",
                    url,
                )
            ):
                continue
            for offer in item["offersV2"]["listings"]:
                if offer.get("isBuyBoxWinner") is not True or offer["availability"][
                    "type"
                ] not in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE", "IN_STOCK_SCARCE"}:
                    continue
                money = offer["price"]["money"]
                if money["currency"] == "INR" and (
                    row := direct_offer("Amazon", title, url, money["amount"])
                ):
                    result.append(row)
                    break
        except (AttributeError, KeyError, TypeError):
            continue
    return result


async def amazon(client, product):
    if not amazon_enabled():
        return None
    try:
        async with asyncio.timeout(12):
            token = await client.post(
                "https://api.amazon.co.uk/auth/o2/token",
                json={
                    "grant_type": "client_credentials",
                    "scope": "creatorsapi::default",
                    "client_id": settings.amazon_client_id.get_secret_value(),
                    "client_secret": settings.amazon_client_secret.get_secret_value(),
                },
            )
            access = token.raise_for_status().json()["access_token"]
            response = await client.post(
                "https://creatorsapi.amazon/catalog/v1/searchItems",
                headers={
                    "Authorization": f"Bearer {access}",
                    "x-marketplace": "www.amazon.in",
                },
                json={
                    "marketplace": "www.amazon.in",
                    "partnerTag": settings.amazon_partner_tag,
                    "keywords": product,
                    "condition": "New",
                    "resources": [
                        "itemInfo.title",
                        "offersV2.listings.price",
                        "offersV2.listings.availability",
                        "offersV2.listings.isBuyBoxWinner",
                    ],
                },
            )
            return amazon_prices(response.raise_for_status().json(), product)
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
        return None


# Model identifiers only. Never substitute a catalogue or comparison price.
AMAZON_PRODUCTS = {
    "B0CS68W626": "Samsung Galaxy S24 5G (Cobalt Violet, 8GB RAM, 128GB)",
    "B0CS6H3Y9G": "Samsung Galaxy S24 5G (Cobalt Violet, 8GB RAM, 256GB)",
    "B0CS5ZZMN8": "Samsung Galaxy S24 5G (Amber Yellow, 8GB RAM, 128GB)",
    "B0DSBVGKVF": "Samsung Galaxy S25 5G (Icyblue, 12GB RAM, 256GB)",
}
AMAZON_HOME = "https://www.amazon.in"


ASIN = r"(?:B[A-Z0-9]{9}|\d{9}[\dX])"


def amazon_candidates(data, product):
    soup = BeautifulSoup(data, "lxml")
    results = {}
    for card in soup.select("[data-asin]"):
        asin = card.get("data-asin", "")
        if not re.fullmatch(ASIN, asin):
            continue
        for link in card.select('a[href*="/dp/"], a[href*="/gp/product/"]'):
            path = link["href"].partition("?")[0].removeprefix(AMAZON_HOME)
            if not re.fullmatch(
                r"/(?:[^/?#]+/)?(?:dp|gp/product)/" + asin + r"(?:/.*)?", path
            ):
                continue
            heading = link.find("h2") or link.find_parent("h2") or card.find("h2")
            label = heading.get_text(" ", strip=True) if heading else ""
            label = (
                label
                or link.get("aria-label")
                or (link.img.get("alt", "") if link.img else "")
            )
            title = " ".join(label.split())[:180]
            if matches(product, title):
                results[asin] = title
                break
    return results


def amazon_page(data, asin, product):
    soup = BeautifulSoup(data, "lxml")
    name = soup.select_one("#productTitle")
    selected = soup.select_one("input#ASIN[value]")
    if not name or not selected or selected["value"] != asin:
        return None
    title = " ".join(name.get_text(" ", strip=True).split())[:180]
    if not matches(product, title):
        raise DifferentProduct
    stock = soup.select_one("#availability")
    if (
        not stock
        or not re.search(r"\bin stock\b", stock.get_text(" ", strip=True), re.I)
        or re.search(
            r"out of stock|not in stock|unavailable",
            stock.get_text(" ", strip=True),
            re.I,
        )
    ):
        return None
    prices = set()
    # Only the primary purchase box. Ignore crossed-out MRP, EMI and recommendations.
    for node in soup.select(
        "#corePriceDisplay_desktop_feature_div .priceToPay, #corePrice_feature_div .priceToPay"
    ):
        label = node.select_one(".a-offscreen")
        text = label.get_text(strip=True) if label else ""
        if not text:
            whole = node.select_one(".a-price-whole")
            symbol = node.select_one(".a-price-symbol")
            cents = node.select_one(".a-price-fraction")
            if not whole or not symbol:
                continue
            text = symbol.get_text(strip=True) + whole.get_text(strip=True).rstrip(".")
            if cents:
                text += "." + cents.get_text(strip=True)
        if re.fullmatch(r"₹\s*[1-9][0-9,]*(?:\.\d{1,2})?", text):
            prices.add(Decimal(text[1:].strip().replace(",", "")))
    if len(prices) == 1:
        return direct_offer("Amazon", title, f"{AMAZON_HOME}/dp/{asin}", prices.pop())
    return None


async def public_amazon(client, product, owner=None):
    failures = (httpx.HTTPError, TimeoutError, ValueError, RecursionError)
    candidates = {}
    query = product
    try:
        async with asyncio.timeout(5):
            url = httpx.URL(AMAZON_HOME + "/s", params={"k": query})
            data = await download(client, url, 5_000_000)
            candidates = amazon_candidates(data, product)
    except failures:
        pass
    candidates = remembered(owner, "Amazon", product, candidates)
    for asin, title in AMAZON_PRODUCTS.items():
        if matches(product, title):
            candidates.setdefault(asin, title)
    if not candidates:
        return None

    async def read(asin):
        url = f"{AMAZON_HOME}/dp/{asin}"
        try:
            async with asyncio.timeout(7):
                data = await download(client, url, 5_000_000)
            offer = amazon_page(data, asin, product)
            if offer:
                return offer
        except DifferentProduct:
            return None
        except failures:
            pass
        return dict(
            store="Amazon", url=url, title=candidates[asin], direct=True, price=None
        )

    return [
        row
        for row in await asyncio.gather(*(read(asin) for asin in list(candidates)[:3]))
        if row
    ]


async def search_stores(product, owner=None):
    async with httpx.AsyncClient(
        trust_env=False, timeout=7, headers={"User-Agent": "Internet-Watchdog/1.0"}
    ) as client:
        groups = await asyncio.gather(
            *(read_store(client, host, product) for host in STORES),
            marketplace(client, SMART, product),
            marketplace(client, CROMA, product),
            flipkart(client, product, owner),
            amazon(client, product)
            if amazon_enabled()
            else public_amazon(client, product, owner),
        )
    return [offer for group in groups if group for offer in group], sum(
        g is not None and (not g or any(o["price"] is not None for o in g))
        for g in groups
    )
