"""Custom public pages use the same bounded, DNS-pinned transport as the catalogue."""

import asyncio
import re
from fnmatch import fnmatchcase
from urllib.parse import parse_qsl
from urllib.robotparser import RobotFileParser

import httpx
from fastapi import HTTPException
from pydantic import HttpUrl

from app.fetcher import FetchError, fetch, validate_url
from app.notice_registry import CANDIDATES

MINIMUM = 900
HELD_HOSTS = {httpx.URL(entry.url).host.removeprefix("www.") for entry in CANDIDATES}


def website_url(raw: str) -> str:
    raw = raw.strip()
    try:
        url = httpx.URL(raw)
        validate_url(url)
        # Keep the root slash used by the worker's HttpUrl representation.
        url = url.copy_with(raw_path=url.raw_path)
        host = url.raw_host.decode("ascii")
        if (
            not raw.lower().startswith("https://")
            or any(char in raw for char in "\\#")
            or any(ord(char) < 32 for char in raw)
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*", host)
            or host.endswith((".local", ".internal", ".home.arpa"))
            or str(HttpUrl(str(url))) != str(url)
            or len(str(url)) > 2048
        ):
            raise ValueError
    except (ValueError, httpx.InvalidURL, FetchError):
        raise HTTPException(
            422, "Enter a public HTTPS page without credentials, ports or fragments."
        ) from None
    if host.removeprefix("www.") in HELD_HOSTS:
        raise HTTPException(422, "This website is on hold for access review.")
    if any(
        re.search(
            r"token|secret|password|signature|session|auth|api.?key|^key$|^sig$",
            key,
            re.I,
        )
        for key, _ in parse_qsl(url.query.decode("ascii"), keep_blank_values=True)
    ):
        raise HTTPException(422, "Remove private access parameters from the URL.")
    return str(url)


def _product_excluded(url: str, directive: str) -> bool:
    # Only interpret wildcard exclusions on unencoded Croma catalogue paths.
    # Deny a matching rule even when a more specific Allow is also present.
    if not re.fullmatch(r"https://www\.croma\.com/[a-zA-Z0-9_-]+/p/\d+", url):
        return True
    path = httpx.URL(url).path.lower()
    pattern = directive.partition(":")[2].strip()
    if any(char in pattern for char in "%[]\\") or "$" in pattern[:-1]:
        return True
    if "?" in pattern:
        return False  # the validated path cannot contain a query string
    return fnmatchcase(path, pattern[:-1] if pattern.endswith("$") else pattern + "*")


async def check_robots(url: str) -> None:
    robots = str(httpx.URL(url).join("/robots.txt"))
    try:
        document = await fetch(
            robots, allowed_urls=frozenset({robots}), follow_redirects=False
        )
    except FetchError as exc:
        if exc.code != "http" or exc.status not in (404, 410):
            raise
    else:
        rules = RobotFileParser()
        try:
            lines = document.body.decode("utf-8-sig").splitlines()
            # Reject HTML fallbacks and patterns the standard parser cannot enforce.
            for line in lines:
                directive = line.partition("#")[0].strip().lower()
                if directive.startswith("<") or (
                    re.match(r"disallow\s*:.*[*$]", directive)
                    and _product_excluded(url, directive)
                ):
                    raise FetchError("blocked")
            rules.parse(lines)
            agent = "Internet-Watchdog"
            if (
                not rules.can_fetch(agent, url)
                or rules.request_rate(agent)
                or (rules.crawl_delay(agent) or 0) > 2
            ):
                raise FetchError("blocked")
        except (ValueError, OverflowError):
            raise FetchError("blocked") from None
    await asyncio.sleep(2)
