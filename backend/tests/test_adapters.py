from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from app.adapters.base import observe
from app.adapters.html import HtmlAdapter
from app.adapters.rss import RssAdapter
from app.schemas.observation import CheckContext, FailedCheck, Observation

FIXTURES = Path(__file__).parent / "fixtures"
CONTEXT = CheckContext(
    source_id=UUID(int=1),
    source_url="https://campus.example/feeds/latest",
    fetched_at=datetime(2026, 12, 16, tzinfo=UTC),
)
PUBLISHED = datetime(2026, 12, 14, 5, tzinfo=UTC)


def test_html_notice():
    page = (FIXTURES / "notices.html").read_bytes()
    result = observe(HtmlAdapter(), CONTEXT, page)
    assert isinstance(result, Observation)
    (item,) = result.items
    assert item.link == CONTEXT.source_url
    assert item.title == "Admissions & Exams"
    assert item.text == "Exam notices Applications open today शुल्क ₹500"
    assert item.published_at == PUBLISHED
    assert result.fetched_at == CONTEXT.fetched_at


def test_cosmetic_changes_do_not_change_hash():
    first = observe(HtmlAdapter(), CONTEXT, b"<p>Open now</p>")
    second = observe(
        HtmlAdapter(), CONTEXT, b"<p> Open    now </p><script>new()</script>"
    )
    assert first.content_hash == second.content_hash


@pytest.mark.parametrize("date", ["unknown", "2026-01-02"])
def test_no_invented_publication_time(date):
    body = f'<time itemprop="datePublished" datetime="{date}">Monday</time>'.encode()
    result = observe(HtmlAdapter(), CONTEXT, body)
    assert result.items[0].published_at is None


def test_rss_preserves_order_and_missing_fields():
    feed = (FIXTURES / "notices.xml").read_bytes()
    result = observe(RssAdapter(), CONTEXT, feed)
    assert isinstance(result, Observation)
    first, second = result.items
    assert first.external_id == "notice-72"
    assert first.title == "Admissions & Exams"
    assert str(first.link) == "https://campus.example/notices/72"
    assert first.text == "Applications open today"
    assert first.published_at == PUBLISHED
    assert second.title == "Registration ends Friday"
    assert (
        second.text is second.link is second.external_id is second.published_at is None
    )


def test_atom_content_and_updated_is_not_publication():
    body = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
        <id>urn:news:42</id><updated>2026-12-15T12:00:00Z</updated>
        <content type="html">&lt;p&gt;Open now&lt;/p&gt;</content>
    </entry></feed>"""
    result = observe(RssAdapter(), CONTEXT, body)
    assert result.items[0].text == "Open now"
    assert result.items[0].external_id == "urn:news:42"
    assert result.items[0].link is None
    assert result.items[0].published_at is None


def test_feed_skips_incomplete_date_and_keeps_description_only_notice():
    body = b"""<rss version="2.0"><channel><item>
        <description>New timetable</description><pubDate>2026-12-16</pubDate>
    </item></channel></rss>"""
    result = observe(RssAdapter(), CONTEXT, body)
    assert result.items[0].text == "New timetable"
    assert result.items[0].published_at is None


@pytest.mark.parametrize(
    "adapter,body,reason",
    [
        (HtmlAdapter(), b" ", "missing_data"),
        (
            HtmlAdapter(),
            b"<title>Loading</title><script>run()</script>",
            "missing_data",
        ),
        (HtmlAdapter(), b"<p>\xff</p>", "parse"),
        (HtmlAdapter(), b"plain text", "parse"),
        (RssAdapter(), b"", "missing_data"),
        (RssAdapter(), b'<rss version="2.0"><channel/></rss>', "missing_data"),
        (RssAdapter(), b"<html><body>Not a feed</body></html>", "parse"),
        (RssAdapter(), b"<rss><channel><item><title>Partial</title></item>", "parse"),
        (
            RssAdapter(),
            b"<rss><channel><item><title>OK</title></item><item/></channel></rss>",
            "parse",
        ),
    ],
)
def test_unusable_input_never_yields_partial_observations(adapter, body, reason):
    result = observe(adapter, CONTEXT, body)
    assert isinstance(result, FailedCheck)
    assert result.reason == reason
