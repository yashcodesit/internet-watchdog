from fastapi import FastAPI

app = FastAPI(title="Internet Watchdog", version="0.1.0")


@app.get("/")
def index() -> dict[str, str]:
    return {"name": app.title, "version": app.version}
