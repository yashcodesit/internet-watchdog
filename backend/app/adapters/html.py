import json
import re
from datetime import datetime
from decimal import Decimal

from bs4 import BeautifulSoup, Tag
from pydantic import HttpUrl

from app.adapters.base import ParseError
from app.schemas.observation import Item


def _text(tag: Tag | None) -> str | None:
    if tag is None:
        return None
    return " ".join(tag.get_text(" ").split()) or None


def _clean(soup: BeautifulSoup) -> None:
    for node in soup.select(
        'script, style, template, noscript, iframe, svg, [hidden], [aria-hidden="true" i]'
    ):
        node.decompose()


def fragment_text(markup: str) -> str | None:
    """Reduce embedded feed markup to the same plain text used for pages."""
    soup = BeautifulSoup(markup, "lxml")
    _clean(soup)
    return _text(soup.body)


def _published_at(soup: BeautifulSoup) -> datetime | None:
    tag = soup.select_one(
        'meta[property="article:published_time"], [itemprop="datePublished"]'
    )
    if tag is None:
        return None
    raw = tag.get("content") or tag.get("datetime")
    if isinstance(raw, str):
        try:
            date = datetime.fromisoformat(raw.strip())
            if date.tzinfo is not None:
                return date
        except ValueError:
            pass
    return None


def _product(soup: BeautifulSoup) -> dict:
    """Only accept a single unambiguous Product with one direct Schema.org Offer."""
    products = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.get_text(), parse_float=Decimal)
        except (ValueError, RecursionError):
            return {}
        for node in data if isinstance(data, list) else [data]:
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph", [])
            if not isinstance(graph, list):
                return {}
            for obj in [node, *graph]:
                if isinstance(obj, dict) and obj.get("@type") == "Product":
                    products.append(obj)
    if len(products) != 1:
        return {}
    offer = products[0].get("offers")
    if isinstance(offer, list) and len(offer) == 1:
        offer = offer[0]
    if not isinstance(offer, dict) or offer.get("@type") != "Offer":
        return {}
    facts = {}
    stock = str(offer.get("availability", "")).replace("http://", "https://")
    if stock in ("https://schema.org/InStock", "https://schema.org/OutOfStock"):
        facts["in_stock"] = stock.endswith("/InStock")
    price, currency = str(offer.get("price")), str(offer.get("priceCurrency"))
    if re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,8})?", price) and re.fullmatch(
        r"[A-Z]{3}", currency
    ):
        facts.update(value=Decimal(price), currency=currency)
    return facts


class HtmlAdapter:
    """Read static HTML without running scripts or loading related resources."""

    def parse(self, body: bytes, *, source_url: HttpUrl) -> tuple[Item, ...]:
        try:
            markup = body.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ParseError("Invalid UTF-8 HTML") from exc
        if not markup.strip():
            return ()
        if "\x00" in markup or not re.search(r"<[a-zA-Z][^<>]*>", markup):
            raise ParseError("Expected HTML markup")
        soup = BeautifulSoup(markup, "lxml")
        product = _product(soup)
        _clean(soup)
        text = _text(soup.body)
        if not text:
            return ()
        return (
            Item(
                link=source_url,
                title=_text(soup.title),
                text=text,
                published_at=_published_at(soup),
                **product,
            ),
        )
