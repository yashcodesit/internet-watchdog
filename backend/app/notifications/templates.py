"""Render both email alternatives from the same stored event evidence."""

from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from unicodedata import normalize

from app.evaluator.conditions import KeywordAppears, NumericThreshold, Stock
from app.monitor import Event
from app.schemas.observation import Item


@dataclass(frozen=True)
class Alert:
    subject: str
    text: str
    html: str


def _clean(value: str) -> str:
    return normalize("NFC", " ".join(value.replace("\x00", "").split()))


def _excerpt(value: str, focus: int = 0, limit: int = 320) -> str:
    start = max(0, min(focus - 80, len(value) - limit))
    end = start + limit
    return ("…" if start else "") + value[start:end] + ("…" if end < len(value) else "")


def headline_for(event: Event) -> str:
    rule = event.condition
    if rule.kind == "result_declared":
        return "Exam result declaration published"
    if rule.kind == "admission_open":
        return "Admissions or registration open"
    if isinstance(rule, KeywordAppears):
        return f"Found “{_excerpt(_clean(rule.keyword), limit=80)}”"
    if isinstance(rule, Stock):
        return "In stock" if rule.in_stock else "Out of stock"
    if isinstance(rule, NumericThreshold):
        comparison = {
            "lt": "below",
            "lte": "at or below",
            "gt": "above",
            "gte": "at or above",
        }
        target = f"{rule.currency or ''} {rule.threshold}".strip()
        return f"Value {comparison[rule.operator]} {target}" + (
            " and in stock" if rule.require_in_stock else ""
        )
    return "Website updated"


def _focus(value: str, prior: str, event: Event) -> int:
    if value == prior:
        return 0
    if isinstance(event.condition, KeywordAppears):
        folded = value.casefold()
        match = folded.find(_clean(event.condition.keyword).casefold())
        if match >= 0:
            if len(folded) == len(value):
                return match
            # Case folding can expand one character into several, e.g. ß to ss.
            for index, char in enumerate(value):
                match -= len(char.casefold())
                if match < 0:
                    return index
    return next(
        (i for i, (a, b) in enumerate(zip(value, prior)) if a != b),
        min(len(value), len(prior)),
    )


def _evidence(item: Item, other: Item | None, event: Event) -> str:
    parts = []
    for field in ("title", "text"):
        value = _clean(getattr(item, field) or "")
        if not value:
            continue
        prior = _clean(getattr(other, field, None) or "")
        parts.append(_excerpt(value, _focus(value, prior, event)))
    if item.value is not None:
        parts.append(f"{item.currency or ''} {item.value}".strip())
    if item.in_stock is not None:
        parts.append("In stock" if item.in_stock else "Out of stock")
    return " · ".join(parts)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Expected an observation time with a timezone")
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def render(event: Event) -> Alert:
    headline = headline_for(event)
    source = str(event.source_url)
    rows = [("Observed", _timestamp(event.observed_at))]
    changes = event.changes
    if changes:
        rows.extend(
            ("What changed" if i == 0 else "Also changed", change)
            for i, change in enumerate(changes)
        )
    else:
        rows.append(("Now", _evidence(event.after, event.before, event)))
    if event.before and not changes:
        label = "Before" + (
            f" ({_timestamp(event.previous_at)})" if event.previous_at else ""
        )
        rows.append((label, _evidence(event.before, event.after, event)))
    text = "\n\n".join(
        [headline, *(f"{label}\n{value}" for label, value in rows), f"Source\n{source}"]
    )
    details = "".join(
        f'<p style="line-height:1.5"><strong>{escape(label)}</strong><br>{escape(value)}</p>'
        for label, value in rows
    )
    html = (
        '<!doctype html><html lang="en"><body style="font-family:Arial,sans-serif;color:#172b40">'
        '<div style="max-width:580px;padding:24px;border-top:4px solid #08796a">'
        '<strong style="color:#08796a">Internet Watchdog</strong>'
        f"<h2>{escape(headline)}</h2>{details}"
        f'<p><strong>Source</strong><br><a href="{escape(source)}">{escape(source)}</a></p>'
        "</div></body></html>"
    )
    return Alert(f"Internet Watchdog | {headline}", text, html)
