"""Offline review records. Importing candidates never grants permission to poll."""

from dataclasses import dataclass
from typing import Literal

import httpx
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.fetcher import validate_url
from app.models import Source


@dataclass(frozen=True)
class Candidate:
    name: str
    url: str
    scope: str
    robots: str
    terms: str
    blocker: str
    references: tuple[str, ...] = ()
    adapter: Literal["html", "rss", "official_notice"] = "html"


WP_RULES = (
    "Wildcard excludes /wp-admin/ except admin-ajax.php. Root is outside that path."
)
PERMISSION = "Publisher requires prior permission for inbound links and reproduction."

CANDIDATES = (
    Candidate(
        "CBSE notices",
        "https://www.cbse.gov.in/cbsenew/cbse.html",
        "Latest @ CBSE public headlines, including Class X and XII declarations",
        "HTTP 404",
        "No polling or reuse grant verified for the notice board.",
        "Confirm permission and identify the notice section independently of PDF links.",
        ("https://www.cbse.gov.in/",),
        adapter="official_notice",
    ),
    Candidate(
        "CBSE results",
        "https://results.cbse.nic.in/",
        "Public declaration banner only",
        "Connection failed",
        "Access terms unavailable.",
        "Endpoint unavailable. CBSE links to DigiLocker. Exclude personal score lookups.",
        ("https://www.cbse.gov.in/",),
    ),
    Candidate(
        "NTA legacy candidate",
        "https://www.nta.ac.in/",
        "Agency notices",
        "Connection failed",
        "Access terms unavailable.",
        "Could not verify this host. Review the non-www site independently.",
    ),
    Candidate(
        "NTA notices",
        "https://nta.ac.in/",
        "Latest @ NTA examination announcements and application windows",
        "HTTP 404",
        "No automated access or reuse grant verified.",
        "Confirm polling terms and separate exams before routing alerts.",
        adapter="official_notice",
    ),
    Candidate(
        "JEE Main",
        "https://jeemain.nta.nic.in/",
        "Public notices by year and session",
        WP_RULES,
        PERMISSION,
        "Obtain linking, excerpt and polling permissions from NTA.",
        (
            "https://jeemain.nta.nic.in/hyperlink-policy/",
            "https://jeemain.nta.nic.in/copyright-policy/",
        ),
    ),
    Candidate(
        "JoSAA",
        "https://josaa.nic.in/",
        "Admission schedules and seat allocation rounds",
        WP_RULES,
        PERMISSION,
        "Obtain linking, excerpt and polling permissions from JoSAA.",
        (
            "https://josaa.nic.in/hyperlink-policy/",
            "https://josaa.nic.in/copyright-policy/",
        ),
    ),
    Candidate(
        "Press Information Bureau",
        "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1",
        "Government press releases for region 1 and language 1",
        "301 to www host, which returned HTML instead of robots directives.",
        "Publisher lists RSS for syndication. Alert excerpt terms unverified.",
        "301 to www. Direct www fetch also redirected. Verify a stable feed and reuse terms.",
        ("https://www.pib.gov.in/ViewRss.aspx?lang=1&reg=1",),
        adapter="rss",
    ),
)


def register_candidates(db: Session) -> int:
    """Insert missing records only. Preserve operator decisions on existing URLs."""
    added = 0
    for candidate in CANDIDATES:
        url = httpx.URL(candidate.url)
        validate_url(url)
        if str(url) != candidate.url:
            raise ValueError(f"Noncanonical candidate: {candidate.name}")
        policy = {
            "reviewed": False,
            "assessment_date": "2026-12-18",
            "name": candidate.name,
            "scope": candidate.scope,
            "robots_url": str(url.join("/robots.txt")),
            "robots": candidate.robots,
            "terms": candidate.terms,
            "references": list(candidate.references),
            "blocker": candidate.blocker,
            "rate": "Publisher quota unverified. No automated polling.",
            "redirects": [],
        }
        statement = (
            insert(Source)
            .values(
                canonical_url=candidate.url,
                adapter=candidate.adapter,
                enabled=False,
                minimum_interval_seconds=10800,
                access_policy=policy,
            )
            .on_conflict_do_nothing(index_elements=[Source.canonical_url])
            .returning(Source.id)
        )
        if db.scalar(statement) is not None:
            added += 1
    return added


if __name__ == "__main__":
    from app.database import engine

    with Session(engine) as session, session.begin():
        count = register_candidates(session)
    print(f"Added {count} disabled candidates. Existing records unchanged.")
