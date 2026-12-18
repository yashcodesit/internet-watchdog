"""Account search shortcuts. Never store photo links or URL parameters."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.auth import CurrentUser
from app.database import Database
from app.models import User
from app.websites import website_url

router = APIRouter(prefix="/searches", tags=["search history"])


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["keyword", "product", "image", "visual"]
    term: str = Field(default="", max_length=180, pattern=r"^[^\x00-\x1f]*$")
    links: list[str] = Field(default_factory=list, max_length=5)
    budget: str = Field(default="", pattern=r"^(?:[0-9]{1,13}(?:\.[0-9]{1,2})?)?$")
    currency: Literal["INR", "USD", "GBP"] = "INR"

    @field_validator("term")
    @classmethod
    def plain_query(cls, value):
        if "://" in value:
            raise ValueError("Use plain search text")
        return value


def history(account: UUID, user: CurrentUser, db: Database, lock=False):
    if user.id != account:
        raise HTTPException(403, "Account changed. Refresh your dashboard.")
    statement = select(User.recent_searches).where(User.id == user.id)
    return db.scalar(statement.with_for_update() if lock else statement)


@router.get("/{account}")
def searches(account: UUID, user: CurrentUser, db: Database):
    return history(account, user, db)


@router.post("/{account}")
def save_search(account: UUID, data: Search, user: CurrentUser, db: Database):
    if data.mode in {"visual", "image"}:
        data.links = []
    if data.mode == "visual":
        data.term = ""
    data.links = [
        website_url(url) for url in data.links if "?" not in url and "#" not in url
    ]
    previous = history(account, user, db, True)
    fields = data.model_dump()
    entry = dict(id=str(uuid4()), at=datetime.now(UTC).isoformat(), **fields)
    rows = [entry] + [
        r for r in previous if any(r.get(k) != v for k, v in fields.items())
    ][:29]
    user.recent_searches = rows
    db.commit()
    return rows


@router.delete("/{account}/{record_id}")
def remove_search(account: UUID, record_id: UUID, user: CurrentUser, db: Database):
    rows = [
        row for row in history(account, user, db, True) if row["id"] != str(record_id)
    ]
    user.recent_searches = rows
    db.commit()
    return rows


@router.delete("/{account}")
def clear_searches(account: UUID, user: CurrentUser, db: Database):
    history(account, user, db, True)
    user.recent_searches = []
    db.commit()
    return []
