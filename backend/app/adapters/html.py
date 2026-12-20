import json
import re
from datetime import datetime
from decimal import Decimal
from unicodedata import normalize
from urllib.parse import urljoin, urlsplit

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


def croma_json(raw: str):
    # Croma descriptions contain literal newlines and some blocks end in an extra brace.
    text = raw.strip()
    obj, end = json.JSONDecoder(strict=False, parse_float=Decimal).raw_decode(text)
    if text[end:].strip() not in ("", "}"):
        raise ValueError("Unexpected product data")
    return obj


def product_schema(soup: BeautifulSoup, croma=False) -> dict:
    """Only accept a single unambiguous Product with one direct Schema.org Offer."""
    products = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = (
                croma_json(script.get_text())
                if croma
                else json.loads(script.get_text(), parse_float=Decimal)
            )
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
    return {"name": products[0].get("name"), "offers": offer}


def _product(soup: BeautifulSoup, croma=False) -> dict:
    row = product_schema(soup, croma)
    if not row:
        return {}
    offer = row["offers"]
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


def _page_facts(soup, source_url):
    facts = {}
    size = 0
    base = soup.find("base", href=True)
    try:
        origin = urljoin(str(source_url), base["href"]) if base else str(source_url)
    except ValueError:
        origin = str(source_url)
    for tag in soup.select(
        'meta[name="description" i], a[href], img, video, audio, source[src], input, select, textarea, button'
    ):
        if tag.name == "meta":
            kind, value = "Description", tag.get("content", "")
        elif tag.name in {"input", "select", "textarea", "button"}:
            if tag.get("type", "").lower() == "hidden":
                continue
            kind = "Control"
            value = " ".join(
                [
                    tag.name,
                    tag.get("type", ""),
                    tag.get("aria-label", ""),
                    tag.get("placeholder", ""),
                    "disabled" if tag.has_attr("disabled") else "",
                ]
            )
        else:
            kind = (
                "Link" if tag.name == "a" else "Image" if tag.name == "img" else "Media"
            )
            target = tag.get("href") or tag.get("data-src") or tag.get("src") or ""
            path = ""
            if target and not target.startswith("#"):
                try:
                    url = urlsplit(urljoin(origin, target))
                    if (
                        url.scheme in ("http", "https")
                        and url.hostname
                        and not url.username
                    ):
                        path = f"{url.scheme}://{url.netloc}{url.path}"
                except ValueError:
                    pass
            label = _text(tag) if kind == "Link" else tag.get("alt")
            value = " ".join([label or tag.get("aria-label", ""), path])
        value = normalize("NFC", " ".join(value.split()))
        if value:
            size += len(value)
            if size > 250000 or len(facts.get(kind, ())) >= 3000:
                raise ParseError("Too many page elements")
            facts.setdefault(kind, []).append(value)
    return facts


class HtmlAdapter:
    """Read static HTML without running scripts or loading related resources."""

    sections = False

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
        product = _product(soup, source_url.host == "www.croma.com")
        _clean(soup)
        page = _page_facts(soup, source_url) if self.sections else None
        if self.sections and soup.body:
            for block in soup.body.select(
                "p, li, div, section, article, tr, br, h1, h2, h3, h4, h5, h6"
            ):
                block.append("\n")
            text = "\n".join(
                line
                for part in soup.body.get_text(" ").splitlines()
                if (line := " ".join(part.split()))
            )
        else:
            text = _text(soup.body)
        if (
            not text
            and page
            and any(key in page for key in ("Image", "Media", "Control", "Link"))
        ):
            text = "No readable body text"
        if not text:
            return ()
        return (
            Item(
                page=page,
                link=source_url,
                title=_text(soup.title),
                text=text,
                published_at=_published_at(soup),
                **product,
            ),
        )


def _public_fields(value, path="", depth=0):
    if depth > 12 or len(path) > 400:
        raise ParseError("Public data is too deeply nested")
    if isinstance(value, dict):
        for key, child in sorted(value.items()):
            name = " ".join(
                re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key).replace("_", " ").split()
            )
            if name and not name.isupper():
                name = name.capitalize()
            if re.search(
                r"password|secret|token|authorization|api.?key|cookie|^session.id$|^script$|^style$",
                name,
                re.I,
            ):
                continue
            yield from _public_fields(
                child, f"{path} / {name}" if path else name, depth + 1
            )
    elif isinstance(value, list):
        if not value:
            yield f"{path or 'List'} · No entries"
        for child in value:
            yield from _public_fields(child, path, depth + 1)
    else:
        raw = str(value) if value is not None else "Not specified"
        if isinstance(value, str) and re.search(r"<[A-Za-z][^>]*>", raw):
            raw = fragment_text(raw) or ""
        if raw.strip():
            yield f"{path or 'Value'} · {' '.join(raw.split())}"


class PublicPageAdapter(HtmlAdapter):
    """An explicitly supplied public page or JSON URL. Never discover other URLs."""

    sections = True

    def parse(self, body: bytes, *, source_url: HttpUrl) -> tuple[Item, ...]:
        if not body.removeprefix(b"\xef\xbb\xbf").lstrip().startswith((b"{", b"[")):
            return super().parse(body, source_url=source_url)
        try:
            data = json.loads(body.decode("utf-8-sig"))
            lines = []
            for line in _public_fields(data):
                if len(lines) >= 2000 or "\x00" in line:
                    raise ParseError("Unsupported public data")
                lines.append(line)
        except (ValueError, RecursionError) as exc:
            raise ParseError("Invalid public data") from exc
        return (Item(link=source_url, text="\n".join(lines)),) if lines else ()
