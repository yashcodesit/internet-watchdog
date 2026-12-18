import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NoticeStatus = Literal["declared", "admission_open", "scheduled", "uncertain", "other"]


class Item(BaseModel):
    """One page, listing or feed entry. Missing fields remain unknown."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: Text | None = None
    link: HttpUrl | None = None
    title: Text | None = None
    notice_status: NoticeStatus | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    text: Text | None = None
    page: dict[str, tuple[str, ...]] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    published_at: AwareDatetime | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    value: Decimal | None = Field(default=None, allow_inf_nan=False)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    in_stock: StrictBool | None = None

    @field_validator("published_at")
    @classmethod
    def publication_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None

    @model_validator(mode="after")
    def validate_facts(self) -> Self:
        if all(v is None for v in (self.title, self.text, self.value, self.in_stock)):
            raise ValueError("An item requires at least one observed fact")
        if self.currency and (self.value is None or self.value < 0):
            raise ValueError("A price requires a nonnegative value")
        return self


class CheckContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    source_url: HttpUrl
    fetched_at: AwareDatetime

    @field_validator("fetched_at")
    @classmethod
    def as_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class Observation(CheckContext):
    status: Literal["ok"] = "ok"
    items: tuple[Item, ...] = Field(min_length=1)

    @property
    def content_hash(self) -> str:
        """Hash ordered facts independently of the source and check time."""
        facts = self.model_dump(mode="json", include={"items"})["items"]
        for item in facts:
            value = item["value"]
            if value is not None:
                number = Decimal(value)
                # Decimal.normalize() can round long values to the context precision.
                sign, digits, _ = number.as_tuple()
                coefficient = "".join(map(str, digits)).rstrip("0")
                item["value"] = (sign, coefficient, number.adjusted()) if number else 0
        payload = json.dumps(facts, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


class FailedCheck(CheckContext):
    status: Literal["error"] = "error"
    reason: Literal["fetch", "blocked", "parse", "missing_data"]


CheckResult = Annotated[Observation | FailedCheck, Field(discriminator="status")]
