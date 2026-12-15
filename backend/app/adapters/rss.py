from datetime import datetime
from email.utils import parsedate_to_datetime
from io import BytesIO
from urllib.parse import urljoin, urlsplit

import feedparser
from pydantic import HttpUrl

from app.adapters.base import ParseError
from app.adapters.html import fragment_text
from app.schemas.observation import Item


def _published_at(raw: str) -> datetime | None:
    # Feedparser can fill in midnight and UTC for incomplete dates.
    for parser in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            date = parser(raw)
        except (ValueError, OverflowError):
            continue
        if date.tzinfo is not None:
            return date
    return None


def _plain(detail: dict) -> str | None:
    value = detail.get("value", "")
    if detail.get("type") in {"text/html", "application/xhtml+xml"}:
        return fragment_text(value)
    return " ".join(value.split()) or None


def _entry(entry: feedparser.FeedParserDict, source_url: HttpUrl) -> Item:
    summary = _plain(entry.get("summary_detail", {}))
    if not summary and entry.get("content"):
        summary = _plain(entry.content[0])
    link = entry.get("link")
    # Feedparser also exposes opaque Atom IDs as links when no URL exists.
    if (
        link
        and entry.get("guidislink")
        and urlsplit(link).scheme not in ("http", "https")
    ):
        link = None
    return Item(
        external_id=entry.get("id") or None,
        link=urljoin(str(source_url), link) if link else None,
        title=_plain(entry.get("title_detail", {})),
        text=summary,
        published_at=_published_at(entry.get("published", "")),
    )


class RssAdapter:
    """Reject incomplete parses so partial feeds cannot replace a baseline."""

    def parse(self, body: bytes, *, source_url: HttpUrl) -> tuple[Item, ...]:
        if not body.strip():
            return ()
        try:
            # Passing a stream prevents Feedparser from opening a path or URL.
            feed = feedparser.parse(
                BytesIO(body),
                response_headers={
                    "content-type": "application/rss+xml",
                    "content-location": str(source_url),
                },
            )
            if feed.bozo or not feed.version.startswith(("rss", "atom")):
                raise ParseError("Invalid feed")
            return tuple(_entry(entry, source_url) for entry in feed.entries)
        except (ValueError, OverflowError) as exc:
            raise ParseError("Invalid feed entry") from exc
