from typing import Protocol

from pydantic import HttpUrl, ValidationError

from app.schemas.observation import (
    CheckContext,
    CheckResult,
    FailedCheck,
    Item,
    Observation,
)


class ParseError(Exception):
    """The source document could not be interpreted."""


class SourceAdapter(Protocol):
    def parse(self, body: bytes, *, source_url: HttpUrl) -> tuple[Item, ...]:
        """Return facts in source order or raise ParseError for malformed input."""
        ...


def observe(adapter: SourceAdapter, context: CheckContext, body: bytes) -> CheckResult:
    """Convert an already fetched document into a check result without network I/O."""
    metadata = context.model_dump(include=set(CheckContext.model_fields))
    try:
        items = adapter.parse(body, source_url=context.source_url)
        if not items:
            return FailedCheck(**metadata, reason="missing_data")
        return Observation(**metadata, items=items)
    except (ParseError, ValidationError):
        return FailedCheck(**metadata, reason="parse")
