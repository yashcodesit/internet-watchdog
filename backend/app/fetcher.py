"""Bounded HTTPS downloads for reviewed public sources."""

import asyncio
import socket
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Literal

import httpx

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TOTAL_SECONDS = 15
_GLOBAL_V6 = ip_network("2000::/3")
_TRANSITION_V6 = (ip_network("2001::/32"), ip_network("2002::/16"))


class FetchError(Exception):
    """Safe failure details for callers. Never include response content or URLs."""

    def __init__(
        self,
        code: Literal[
            "blocked",
            "redirect",
            "timeout",
            "network",
            "http",
            "size",
            "encoding",
            "empty",
        ],
        status: int | None = None,
    ):
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class Document:
    url: str
    body: bytes


def _approved(url: httpx.URL, allowed_urls: frozenset[str]) -> None:
    if (
        url.scheme != "https"
        or not url.raw_host
        or url.port is not None
        or url.userinfo
        or url.fragment
        or b"%" in url.raw_host
        or str(url) not in allowed_urls
    ):
        raise FetchError("blocked")


async def _destination(host: str) -> str:
    answers = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    if not answers:
        raise FetchError("network")
    for *_, address in answers:
        ip = ip_address(address[0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or str(ip) == "168.63.129.16"  # Azure platform virtual IP
            or isinstance(ip, IPv6Address)
            and (ip not in _GLOBAL_V6 or any(ip in net for net in _TRANSITION_V6))
        ):
            raise FetchError("blocked")
    return str(ip_address(answers[0][4][0]))


async def _read_body(response: httpx.Response) -> bytes:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise FetchError("encoding")
    length = response.headers.get("content-length")
    if length is not None:
        if (
            not length.isascii()
            or not length.isdecimal()
            or len(length) > 20
            or int(length) > MAX_BYTES
        ):
            raise FetchError("size")
    body = bytearray()
    async for chunk in response.aiter_raw():
        if len(body) + len(chunk) > MAX_BYTES:
            raise FetchError("size")
        body.extend(chunk)
    if not body:
        raise FetchError("empty")
    return bytes(body)


async def _download(url: httpx.URL, allowed_urls: frozenset[str]) -> Document:
    for hop in range(MAX_REDIRECTS + 1):
        _approved(url, allowed_urls)
        host = url.raw_host.decode("ascii")
        destination = await _destination(host)
        # Each hop gets a new connection, even when two hosts share an IP.
        # Keep TLS and HTTP bound to the reviewed host without a second DNS lookup.
        request = httpx.Request(
            "GET",
            url.copy_with(host=destination),
            headers={
                "Host": url.netloc,
                "Accept-Encoding": "identity",
                "User-Agent": "Internet-Watchdog/0.1",
            },
            extensions={"sni_hostname": host, "timeout": httpx.Timeout(5).as_dict()},
        )
        async with httpx.AsyncHTTPTransport(trust_env=False) as transport:
            response = await transport.handle_async_request(request)
            try:
                status = response.status_code
                if status == 200:
                    return Document(str(url), await _read_body(response))
                if status not in (301, 302, 303, 307, 308):
                    raise FetchError("http", status)
                locations = response.headers.get_list("location")
                if (
                    hop == MAX_REDIRECTS
                    or len(locations) != 1
                    or not locations[0].strip()
                ):
                    raise FetchError("redirect", status)
                try:
                    url = url.join(locations[0])
                except (httpx.InvalidURL, ValueError):
                    raise FetchError("redirect", status) from None
            finally:
                await response.aclose()
    raise FetchError("redirect")


async def fetch(url: str, *, allowed_urls: frozenset[str] = frozenset()) -> Document:
    """Fetch an exact, canonical URL from a trusted registry, including each redirect."""
    try:
        async with asyncio.timeout(TOTAL_SECONDS):
            return await _download(httpx.URL(url), allowed_urls)
    except (TimeoutError, httpx.TimeoutException):
        raise FetchError("timeout") from None
    except httpx.InvalidURL:
        raise FetchError("blocked") from None
    except (OSError, httpx.HTTPError):
        raise FetchError("network") from None
