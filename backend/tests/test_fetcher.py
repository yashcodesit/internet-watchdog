import asyncio
import socket
import ssl
from unittest.mock import AsyncMock

import httpcore
import pytest

from app import fetcher
from app.fetcher import Document, FetchError, fetch

pytestmark = pytest.mark.anyio
URL = "https://news.example.org/latest"
NEXT = "https://news.example.org/feed"
ALLOWED = frozenset({URL, NEXT})
PUBLIC = "93.184.216.34"


def answers(*ips):
    return [(0, 0, 0, "", (ip, 443)) for ip in ips]


def reply(status=200, headers="", body=b"news"):
    head = f"HTTP/1.1 {status} Test\r\n{headers}Connection: close\r\n\r\n"
    return httpcore.AsyncMockStream([head.encode(), body])


@pytest.fixture
async def network(monkeypatch):
    # Replace only DNS and TCP. HTTPX still builds requests and parses HTTP.
    dns = AsyncMock(return_value=answers(PUBLIC))
    tcp = AsyncMock(return_value=reply())
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", tcp)
    return dns, tcp


async def test_worker_gets_retry_header_and_never_follows_redirect(network):
    _, tcp = network
    tcp.return_value = reply(429, "Retry-After: 120\r\n")
    with pytest.raises(FetchError) as error:
        await fetch(URL, allowed_urls=ALLOWED)
    assert error.value.retry_after == "120"
    tcp.return_value = reply(302, f"Location: {NEXT}\r\n")
    with pytest.raises(FetchError, match="redirect"):
        await fetch(URL, allowed_urls=ALLOWED, follow_redirects=False)
    assert tcp.await_count == 2


@pytest.mark.parametrize("ip", [PUBLIC, "2606:4700:4700::1111"])
async def test_pins_address_but_preserves_tls_and_host(network, ip):
    dns, tcp = network
    dns.return_value = answers(ip)
    stream = tcp.return_value
    stream.start_tls = AsyncMock(return_value=stream)
    stream.write = AsyncMock()
    assert await fetch(URL, allowed_urls=ALLOWED) == Document(URL, b"news")
    dns.assert_awaited_once()
    assert tcp.await_args.args == (ip, 443)
    tls = stream.start_tls.await_args.kwargs
    assert tls["server_hostname"] == "news.example.org"
    assert tls["ssl_context"].check_hostname
    assert tls["ssl_context"].verify_mode == ssl.CERT_REQUIRED
    request = stream.write.await_args_list[0].args[0].lower()
    assert b"host: news.example.org\r\n" in request
    assert b"accept-encoding: identity\r\n" in request


@pytest.mark.parametrize(
    "url",
    [
        "http://news.example.org/latest",
        "file:///etc/hosts",
        "https://user:pass@news.example.org/latest",
        "https://news.example.org:8443/",
        "https://[bad",
        URL + "#fragment",
    ],
)
async def test_invalid_even_if_listed(network, url):
    dns, tcp = network
    with pytest.raises(FetchError, match="blocked"):
        await fetch(url, allowed_urls=frozenset({url}))
    dns.assert_not_awaited()
    tcp.assert_not_awaited()


async def test_default_deny_and_exact_matching(network):
    dns, _ = network
    with pytest.raises(FetchError, match="blocked"):
        await fetch(URL)
    for url in (
        URL + "?extra=1",
        URL + "/other",
        "https://sub.news.example.org/latest",
    ):
        with pytest.raises(FetchError, match="blocked"):
            await fetch(url, allowed_urls=ALLOWED)
    dns.assert_not_awaited()


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "168.63.129.16",
        "100.64.0.1",
        "224.0.0.1",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
    ],
)
async def test_mixed_dns_answers_rejected_before_connect(network, ip):
    dns, tcp = network
    dns.return_value = answers(PUBLIC, ip)
    with pytest.raises(FetchError, match="blocked"):
        await fetch(URL, allowed_urls=ALLOWED)
    tcp.assert_not_awaited()


async def test_relative_redirect(network):
    _, tcp = network
    tcp.side_effect = [reply(302, "Location: /feed\r\n"), reply()]
    assert await fetch(URL, allowed_urls=ALLOWED) == Document(NEXT, b"news")


async def test_rebinding_on_approved_redirect(network):
    dns, tcp = network
    dns.side_effect = [answers(PUBLIC), answers("127.0.0.1")]
    tcp.return_value = reply(301, "Location: /feed\r\n")
    with pytest.raises(FetchError, match="blocked"):
        await fetch(URL, allowed_urls=ALLOWED)
    tcp.assert_awaited_once()


@pytest.mark.parametrize("target", ["//other.example.org/feed", "https://[bad"])
async def test_unlisted_redirect_never_resolved(network, target):
    dns, tcp = network
    tcp.return_value = reply(307, f"Location: {target}\r\n")
    with pytest.raises(FetchError, match="blocked"):
        await fetch(URL, allowed_urls=ALLOWED)
    dns.assert_awaited_once()
    tcp.assert_awaited_once()


async def test_redirect_budget(network):
    _, tcp = network
    tcp.side_effect = lambda *args, **kwargs: reply(308, "Location: /latest\r\n")
    with pytest.raises(FetchError, match="redirect"):
        await fetch(URL, allowed_urls=ALLOWED)
    assert tcp.await_count == fetcher.MAX_REDIRECTS + 1


@pytest.mark.parametrize(
    "headers",
    ["", "Location: /feed\r\nLocation: /latest\r\n"],
)
async def test_invalid_redirect(network, headers):
    _, tcp = network
    tcp.return_value = reply(302, headers)
    with pytest.raises(FetchError, match="redirect"):
        await fetch(URL, allowed_urls=ALLOWED)
    tcp.assert_awaited_once()


async def test_connect_timeout(network):
    _, tcp = network
    tcp.side_effect = httpcore.ConnectTimeout("private details")
    with pytest.raises(FetchError, match="^timeout$"):
        await fetch(URL, allowed_urls=ALLOWED)


@pytest.mark.parametrize("status", [204, 206, 403, 429, 500])
async def test_no_partial_or_error_pages(network, status):
    _, tcp = network
    tcp.return_value = reply(status, body=b"private details")
    with pytest.raises(FetchError) as error:
        await fetch(URL, allowed_urls=ALLOWED)
    assert error.value.status == status
    assert str(error.value) == "http"


@pytest.mark.parametrize(
    "headers,body,code",
    [
        ("Content-Length: 5\r\n", b"", "size"),
        ("Transfer-Encoding: chunked\r\n", b"3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n", "size"),
        ("Content-Encoding: gzip\r\n", b"x", "encoding"),
        ("", b"", "empty"),
        ("Content-Length: 4\r\n", b"x", "network"),
    ],
)
async def test_body_limits(network, monkeypatch, headers, body, code):
    monkeypatch.setattr(fetcher, "MAX_BYTES", 4)
    _, tcp = network
    tcp.return_value = reply(headers=headers, body=body)
    with pytest.raises(FetchError, match=code):
        await fetch(URL, allowed_urls=ALLOWED)


async def test_dns_error(network):
    dns, _ = network
    dns.side_effect = socket.gaierror("private details")
    with pytest.raises(FetchError, match="^network$"):
        await fetch(URL, allowed_urls=ALLOWED)


async def test_total_deadline_includes_dns(network, monkeypatch):
    dns, tcp = network

    async def stalled(*args, **kwargs):
        await asyncio.sleep(5)

    dns.side_effect = stalled
    monkeypatch.setattr(fetcher, "TOTAL_SECONDS", 0.01)
    with pytest.raises(FetchError, match="timeout"):
        await fetch(URL, allowed_urls=ALLOWED)
    tcp.assert_not_awaited()
