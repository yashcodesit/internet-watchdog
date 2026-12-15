import re
from datetime import datetime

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
            ),
        )
