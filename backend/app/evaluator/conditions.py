from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.observation import Text


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AlertPolicy(Rule):
    alert_initial: StrictBool = False
    rearm: StrictBool = True


class KeywordAppears(Rule):
    kind: Literal["keyword_appears"] = "keyword_appears"
    keyword: Text = Field(pattern=r"^[^\x00]+$")


class TextChanged(Rule):
    kind: Literal["text_changed"] = "text_changed"
    include_product: StrictBool = Field(
        default=False, exclude_if=lambda value: not value
    )


class NoticeRule(Rule):
    exam: Text | None = Field(default=None, max_length=100, pattern=r"\w")
    year: int | None = Field(default=None, strict=True, ge=1900, le=2199)
    session: int | None = Field(default=None, strict=True, ge=1, le=99)


class ResultDeclared(NoticeRule):
    kind: Literal["result_declared"] = "result_declared"


class AdmissionOpen(NoticeRule):
    kind: Literal["admission_open"] = "admission_open"


class NumericThreshold(Rule):
    kind: Literal["numeric_threshold"] = "numeric_threshold"
    operator: Literal["lt", "lte", "gt", "gte"]
    threshold: Decimal = Field(allow_inf_nan=False)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    require_in_stock: StrictBool = False

    @model_validator(mode="after")
    def validate_price(self) -> Self:
        if self.currency and self.threshold < 0:
            raise ValueError("A price threshold cannot be negative")
        return self


class Stock(Rule):
    kind: Literal["stock"] = "stock"
    in_stock: StrictBool = True


Condition = Annotated[
    KeywordAppears
    | TextChanged
    | ResultDeclared
    | AdmissionOpen
    | NumericThreshold
    | Stock,
    Field(discriminator="kind"),
]
