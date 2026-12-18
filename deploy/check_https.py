"""Local rehearsal only. Trust the test CA in this process and create a test account."""

import secrets
import ssl
import sys
from uuid import uuid4

import httpx

if __name__ == "__main__":
    context = ssl.create_default_context(cafile=sys.argv[1])
    credentials = {
        "email": f"rehearsal-{uuid4().hex}@example.org",
        "password": secrets.token_hex(10),
    }
    with httpx.Client(
        base_url="https://localhost", verify=context, trust_env=False, timeout=15
    ) as client:
        redirect = client.get("http://localhost/api/health/ready")
        assert redirect.status_code == 308
        assert redirect.headers["location"] == "https://localhost/api/health/ready"
        page = client.get("/").raise_for_status()
        assert "/assets/" in page.text and "content-security-policy" in page.headers
        assert client.get("/api/health/ready").json() == {"status": "ready"}
        client.headers.update(
            {"Origin": "https://localhost", "X-Watchdog-Request": "1"}
        )
        client.post("/api/auth/register", json=credentials).raise_for_status()
        login = client.post("/api/auth/login", json=credentials).raise_for_status()
        cookie = login.headers["set-cookie"].lower()
        assert cookie.startswith("__host-watchdog=")
        assert all(flag in cookie for flag in ("secure", "httponly", "samesite=strict"))
        assert client.get("/api/auth/me").json()["email"] == credentials["email"]
        denied = client.post(
            "/api/auth/logout", headers={"Origin": "https://other.example"}
        )
        assert denied.status_code == 403
        client.post("/api/auth/logout").raise_for_status()
        assert client.get("/api/auth/me").status_code == 401
        print(
            "HTTPS, redirect, frontend, readiness, secure session and origin checks passed"
        )
