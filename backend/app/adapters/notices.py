"""Read public headline evidence only. Linked documents are never fetched."""

import re
from unicodedata import normalize
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pydantic import HttpUrl

from app.adapters.base import ParseError
from app.adapters.html import _clean
from app.schemas.observation import Item, NoticeStatus

BOARDS = {
    "https://www.cbse.gov.in/cbsenew/cbse.html": "CBSE",
    "https://nta.ac.in/": "NTA",
}

_RESULT = re.compile(r"\b(?:results?|scores?|scorecards?)\b")
_ADMISSION = re.compile(
    r"\b(?:admissions?|applications?|registrations?) (?:are |is |have been |has been )?"
    r"(?:now )?(?:open|opened|reopened|started|live|underway)\b"
    r"|\b(?:invites applications|applications (?:are )?invited) for admissions?\b"
)
_UNCONFIRMED = re.compile(
    r"\b(?:not|no|never|expected|likely|tentative(?:ly)?|rumou?rs?|fake|false|"
    r"unconfirmed|speculation|might|could|may (?:be|declare|release|announce)|denies|clarification|withdrawn|"
    r"cancelled|postponed|withheld|correction|retracted|reportedly|if)\b|\?"
)
_FUTURE = re.compile(
    r"\b(?:will|shall|would|soon|tomorrow|upcoming|scheduled?|proposed|"
    r"dates?|timeline|next (?:week|month|year)|to be|to declare|to release|to announce)\b"
)
_DECLARED = re.compile(
    r"^(?:notification of result declaration class\s*[-–—]?\s*(?:xii|x|10|12)\b"
    r"|declaration of the result\s*/\s*nta scores for the joint entrance examination\b)"
    r"|"
    r"^(?:cbse|nta|national testing agency) (?:has )?(?:declares|declared|announces|"
    r"announced|releases|released|publishes|published)\b.{0,140}\b(?:results?|scores?|scorecards?)\b"
    r"|\b(?:results?|scores?|scorecards?) (?:have been |has been |are |is )?"
    r"(?:now )?(?:declared|released|announced|published|available now)\b"
)


def classify(headline: str) -> NoticeStatus:
    text = " ".join(normalize("NFKC", headline).casefold().split())
    text = re.sub(r"^(?:press release|public notice)\s*[:–-]\s*", "", text)
    admission = _ADMISSION.search(text)
    if not _RESULT.search(text) and not admission:
        return "other"
    if _UNCONFIRMED.search(text):
        return "uncertain"
    if _FUTURE.search(text) or re.search(
        r"\b(?:anticipated|forthcoming|planned|provisional timetable)\b", text
    ):
        return "scheduled"
    if re.search(
        r"\b(?:before|ahead of|regarding|about|after|answer keys?|admit cards?|"
        r"provisional|guidelines?|update|delay|when|how|whether|pending|yet|awaited|"
        r"recruitment|tenders?|quiz|competition|mock test|revaluation|re-evaluation)\b",
        text,
    ):
        return "uncertain"
    if admission:
        if _RESULT.search(text) or re.search(
            r"\b(?:closed|closing|deadline|extended|withdrawal|revaluation|rechecking|"
            r"objections?|challenges?|recruitment|jobs?|tenders?|vacancies|webinars?|workshops?|"
            r"open (?:on|from|next|starting|in|this|by)|open \d{1,2})\b",
            text,
        ):
            return "uncertain"
        return "admission_open"
    return "declared" if _DECLARED.search(text) else "uncertain"


class NoticeAdapter:
    """Conservative English parser for the two simulated Latest sections."""

    def parse(self, body: bytes, *, source_url: HttpUrl) -> tuple[Item, ...]:
        board = BOARDS.get(str(source_url))
        if not board:
            raise ParseError("Unknown notice board")
        try:
            soup = BeautifulSoup(body.decode("utf-8-sig"), "lxml")
        except UnicodeError as exc:
            raise ParseError("Invalid notice encoding") from exc
        _clean(soup)
        headings = [
            tag
            for tag in soup.select("h1,h2,h3,h4,h5,h6")
            if " ".join(tag.get_text(" ").split()).casefold()
            == f"latest @ {board}".casefold()
        ]
        if len(headings) != 1:
            raise ParseError("Missing or ambiguous notice section")
        section = headings[0].find_next_sibling()
        if section and section.name in ("div", "section"):
            children = section.find_all(recursive=False)
            if len(children) != 1:
                raise ParseError("Ambiguous notice layout")
            section = children[0]
        if not section or section.name not in ("ul", "ol", "table"):
            raise ParseError("Unknown notice layout")
        notices: dict[str, Item] = {}
        for row in section.select("tr" if section.name == "table" else "li"):
            if row.find("th") and not row.find("td"):
                continue
            anchors = row.find_all("a", href=True)
            if len(anchors) != 1 or row.find(["table", "ul", "ol"]):
                raise ParseError("Expected one notice per row")
            anchor = anchors[0]
            href = str(anchor["href"]).strip()
            if not href or href.startswith("#"):
                raise ParseError("Missing notice identity")
            link = HttpUrl(urljoin(str(source_url), href))
            if (
                link.scheme != "https"
                or link.host != source_url.host
                or link.username
                or link.password
                or link.port != 443
            ):
                raise ParseError("Unexpected notice destination")
            for stamp in row.select("time"):
                if re.fullmatch(
                    r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", stamp.get_text(strip=True)
                ):
                    stamp.decompose()
            title = " ".join(row.get_text(" ").split())
            if board == "NTA":
                title = re.sub(
                    r"^\d{1,2} (?:January|February|March|April|May|June|July|August|"
                    r"September|October|November|December) \d{4} ",
                    "",
                    title,
                    flags=re.I,
                )
                title = re.sub(r"\bread more$", "", title, flags=re.I).strip()
            if not title:
                raise ParseError("Missing notice title")
            key = str(link).split("#")[0]
            item = Item(link=key, title=title, notice_status=classify(title))
            if key in notices and notices[key] != item:
                raise ParseError("Conflicting notice headlines")
            notices[key] = item
        return tuple(notices.values())
