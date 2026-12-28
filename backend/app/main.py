from time import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .auth import router as auth_router
from .channels import router as channels_router
from .database import engine
from .quick_checks import router as checks_router
from .searches import router as searches_router
from .watches import router as watches_router

app = FastAPI(title="Internet Watchdog", version="0.1.0")
app.include_router(auth_router)
app.include_router(channels_router)
app.include_router(watches_router)
app.include_router(checks_router)
app.include_router(searches_router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Validation errors must not echo passwords or verification codes.
    path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
    if path.startswith("/channels"):
        return JSONResponse(
            status_code=422, content={"detail": "Invalid channel request"}
        )
    if path.startswith("/websites"):
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Check the URL, monitoring permission and rule settings."
            },
        )
    if path.startswith("/auth/"):
        message = "Provide a valid email and password"
        if path.rstrip("/") == "/auth/forgot-password":
            message = "Provide a valid account email"
        if path.rstrip("/") == "/auth/reset-password":
            message = "Check the email, 32-character reset code and 8 to 20 character password."
        if path.rstrip("/") == "/auth/register":
            message = "Provide a valid email and a password of 8 to 20 characters"
        return JSONResponse(status_code=422, content={"detail": message})
    return await request_validation_exception_handler(request, exc)


@app.get("/")
def index() -> dict[str, str]:
    return {"name": app.title, "version": app.version}


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/monitor/{change_at}", include_in_schema=False)
def monitor_probe(change_at: int, response: Response) -> dict[str, str]:
    """Controlled public transition for end-to-end checks. No stored state."""
    response.headers["Cache-Control"] = "no-store"
    return {"status": "published" if time() >= change_at else "pending"}


@app.get("/health/ready", responses={503: {"description": "Database unavailable"}})
def ready() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1").scalar_one()
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return {"status": "ready"}
