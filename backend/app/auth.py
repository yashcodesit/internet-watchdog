"""Cookie authentication and ownership dependencies for the watchdog API."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.database import Database
from app.models import LoginSession, User, Watch
from app.security.passwords import AttemptLimiter, hash_password, password_matches

SESSION_LIFETIME = timedelta(days=7)
_attempts = AttemptLimiter()


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    # Existing users may have registered under the former 256-character limit.
    password: SecretStr = Field(min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class Registration(Credentials):
    password: SecretStr = Field(min_length=8, max_length=20)


class Account(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _cookie(request: Request) -> str:
    return "__Host-watchdog" if request.url.scheme == "https" else "watchdog_dev"


def protect_request(
    request: Request,
    response: Response,
    marker: Annotated[
        str | None,
        Header(alias="X-Watchdog-Request", description="Set to 1 on all writes."),
    ] = None,
) -> None:
    response.headers["Cache-Control"] = "no-store"
    local_http = request.url.scheme == "http"
    if local_http and (
        request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or not request.client
        or request.client.host not in {"127.0.0.1", "::1"}
    ):
        raise HTTPException(403, "HTTPS required")
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    # Require a non-simple browser request. The API has no cross-origin grants.
    origin = request.headers.get("origin")
    permitted = {str(request.base_url).rstrip("/")}
    if local_http:
        permitted.add("http://127.0.0.1:5173")
    if marker != "1" or (origin is not None and origin not in permitted):
        raise HTTPException(403, "Invalid request origin or CSRF header")


router = APIRouter(
    prefix="/auth", tags=["auth"], dependencies=[Depends(protect_request)]
)


def _throttle(request: Request, email: str) -> None:
    host = request.client.host if request.client else "unknown"
    if not _attempts.allow(f"ip:{host}", 30) or not _attempts.allow(
        f"{request.url.path}:{_digest(email)}", 5
    ):
        raise HTTPException(429, "Too many attempts", headers={"Retry-After": "60"})


def _session_hash(request: Request) -> str | None:
    value = request.cookies.get(_cookie(request))
    return _digest(value) if value else None


def current_user(
    request: Request, db: Database, _: Annotated[None, Depends(protect_request)]
) -> User:
    token_hash = _session_hash(request)
    if token_hash:
        user = db.scalar(
            select(User)
            .join(LoginSession)
            .where(
                LoginSession.token_hash == token_hash,
                LoginSession.expires_at > func.now(),
            )
        )
        if user is not None:
            return user
    raise HTTPException(401, "Authentication required")


CurrentUser = Annotated[User, Depends(current_user)]


def owned_watch(
    watch_id: UUID, request: Request, user: CurrentUser, db: Database
) -> Watch:
    query = select(Watch).where(Watch.id == watch_id, Watch.user_id == user.id)
    if request.method in {"PATCH", "DELETE"}:
        query = query.with_for_update()
    watch = db.scalar(query)
    if watch is None:
        raise HTTPException(404, "Watch not found")
    return watch


@router.post("/register", status_code=201, response_model=Account)
def register(credentials: Registration, request: Request, db: Database):
    _throttle(request, credentials.email)
    statement = (
        insert(User)
        .values(
            email=credentials.email,
            password_hash=hash_password(credentials.password.get_secret_value()),
        )
        .on_conflict_do_nothing()
        .returning(User)
    )
    user = db.scalar(statement)
    if user is None:
        raise HTTPException(409, "Account already registered")
    account = Account.model_validate(user)
    db.commit()
    return account


@router.post("/login", response_model=Account)
def login(credentials: Credentials, request: Request, response: Response, db: Database):
    _throttle(request, credentials.email)
    user = db.scalar(select(User).where(func.lower(User.email) == credentials.email))
    if not password_matches(
        credentials.password.get_secret_value(), user.password_hash if user else None
    ):
        raise HTTPException(401, "Invalid email or password")
    account = Account.model_validate(user)
    previous = _session_hash(request)
    if previous:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == previous))
    token = secrets.token_urlsafe(32)
    db.add(
        LoginSession(
            user_id=user.id,
            token_hash=_digest(token),
            expires_at=datetime.now(UTC) + SESSION_LIFETIME,
        )
    )
    db.commit()
    response.set_cookie(
        _cookie(request),
        token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="strict",
    )
    return account


@router.get("/me", response_model=Account)
def me(user: CurrentUser):
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Database) -> None:
    token_hash = _session_hash(request)
    if token_hash:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == token_hash))
        db.commit()
    response.delete_cookie(
        _cookie(request),
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="strict",
    )
