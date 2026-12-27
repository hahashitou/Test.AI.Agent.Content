from pathlib import Path

import httpx
import pytest

from ai_content_service.main import create_app
from ai_content_service.settings import Settings


EXAMPLE_USER_ID = "example-user"
EXAMPLE_CATALOG_ID = "example-catalog"
EXAMPLE_SESSION_ID = "example-session"


@pytest.fixture
def app(tmp_path: Path):
    content_root = tmp_path / "content"
    video = content_root / EXAMPLE_CATALOG_ID / "Video"
    video.mkdir(parents=True)
    (video / "lesson.mp4").write_bytes(b"video-data")
    return create_app(
        Settings(
            allow_anonymous=False,
            document_backend="memory",
            storage_backend="local",
            local_content_path=content_root,
        )
    )


@pytest.fixture
async def client(app):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": EXAMPLE_USER_ID},
        ) as value:
            yield value


@pytest.mark.asyncio
async def test_player_session_lifecycle(client: httpx.AsyncClient):
    created = await client.post(
        "/v1/PlayerSessions",
        json={
            "type": "ContentConsumption",
            "name": "Study",
            "catalogIds": [EXAMPLE_CATALOG_ID],
        },
    )
    assert created.status_code == 200
    session = created.json()
    assert session["userId"] == EXAMPLE_USER_ID
    assert session["id"].startswith("PlayerSession-")

    listed = await client.get("/v1/PlayerSessions?$select=id,name")
    assert listed.json() == [{"id": session["id"], "name": "Study"}]

    fetched = await client.get(f"/v1/PlayerSessions/{session['id']}")
    assert fetched.status_code == 200

    deleted = await client.delete(f"/v1/PlayerSessions/{session['id']}")
    assert deleted.status_code == 204
    assert (await client.get(f"/v1/PlayerSessions/{session['id']}")).status_code == 404


@pytest.mark.asyncio
async def test_completed_progress_cannot_regress(client: httpx.AsyncClient):
    created = await client.get(
        f"/v1/LearnerProgress/Catalog/{EXAMPLE_CATALOG_ID}"
    )
    progress = created.json()
    progress["state"] = "Completed"
    progress["progress"] = 100
    completed = await client.put(
        f"/v1/LearnerProgress/{progress['id']}",
        json=progress,
    )
    assert completed.status_code == 200

    regressed = completed.json()
    regressed["state"] = "Started"
    regressed["progress"] = 50
    response = await client.put(
        f"/v1/LearnerProgress/{progress['id']}",
        json=regressed,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_summary_and_content_endpoints(client: httpx.AsyncClient):
    summary = await client.post(
        "/v1/LearningObjects/Summary",
        json={
            "name": "Summary",
            "sessionId": EXAMPLE_SESSION_ID,
            "catalogId": EXAMPLE_CATALOG_ID,
        },
    )
    assert summary.status_code == 200
    assert summary.json()["generationStatus"] == "Pending"

    content = await client.get(
        "/v1/Content/all-content",
        params={"catalogId": EXAMPLE_CATALOG_ID},
    )
    assert content.status_code == 200
    assert content.json()["Video"][0]["name"] == "lesson.mp4"

    download = await client.get(
        "/v1/Content/download",
        params={"blobName": f"{EXAMPLE_CATALOG_ID}/Video/lesson.mp4"},
    )
    assert download.status_code == 200
    assert download.content == b"video-data"


@pytest.mark.asyncio
async def test_authentication_is_required(app):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as unauthenticated:
            response = await unauthenticated.get("/v1/PlayerSessions")
    assert response.status_code == 401
