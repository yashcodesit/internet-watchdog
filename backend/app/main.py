from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from .database import engine

app = FastAPI(title="Internet Watchdog", version="0.1.0")


@app.get("/")
def index() -> dict[str, str]:
    return {"name": app.title, "version": app.version}


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", responses={503: {"description": "Database unavailable"}})
def ready() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1").scalar_one()
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return {"status": "ready"}
