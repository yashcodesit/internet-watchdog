import pytest
from sqlalchemy import select

from app.models import User


@pytest.mark.anyio
async def test_private_search_records(client, db):
    headers = {"X-Watchdog-Request": "1"}

    async def login(email):
        credentials = {"email": email, "password": "search-test-only"}
        for action in ("register", "login"):
            assert (
                await client.post("/auth/" + action, json=credentials, headers=headers)
            ).is_success
        return "/searches/" + str(db.scalar(select(User.id).where(User.email == email)))

    path = await login("first@example.org")
    assert (await client.get(path)).json() == []
    entry = {
        "mode": "product",
        "term": "S25",
        "budget": "75000",
        "links": ["https://shop.example/item?token=hidden"],
    }
    assert (await client.post(path, json=entry)).status_code == 403
    for i in range(31):
        response = await client.post(
            path, json=entry | {"term": f"Item {i}"}, headers=headers
        )
        assert response.is_success
    rows = response.json()
    assert len(rows) == 30 and rows[0]["term"] == "Item 30"
    assert "hidden" not in response.text
    assert (
        await client.delete(path + "/" + rows[0]["id"], headers=headers)
    ).json() == rows[1:]
    photo = {"mode": "visual", "links": ["https://photos.example/picture.jpg"]}
    for _ in range(2):
        saved = await client.post(path, json=photo, headers=headers)
        assert saved.json()[0]["links"] == [] and len(saved.json()) == 30
    assert (await client.delete(path, headers=headers)).json() == []
    assert (await client.post(path, json=entry, headers=headers)).is_success
    other = await login("second@example.org")
    assert (await client.get(other)).json() == []
    assert (await client.get(path)).status_code == 403
    assert (await client.delete(path, headers=headers)).status_code == 403
