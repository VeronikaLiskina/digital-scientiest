import pytest

from app.core.config import settings
from app.models.source_file import SourceFile
from conftest import TestingSessionLocal
from pdf_fixtures import make_pdf


@pytest.fixture(autouse=True)
def isolated_uploads(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))


async def upload(client, name="article.pdf"):
    response = await client.post("/api/source-files/upload", files={
        "file": (name, make_pdf(name), "application/pdf"),
    })
    assert response.status_code == 201
    return response.json()


@pytest.mark.asyncio
async def test_create_source_file_rejects_client_paths(client):
    response = await client.post("/api/source-files", json={
        "file_name": "article.pdf", "file_path": "uploads/article.pdf",
        "file_type": "application/pdf", "processing_status": "new",
    })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_source_file_requires_upload(client):
    response = await client.post("/api/source-files", json={"comment": "Manual note"})
    assert response.status_code == 405


@pytest.mark.asyncio
async def test_process_source_file_returns_accepted_celery_task(client, monkeypatch):
    from app.services import pdf_processing_queue

    source_id = (await upload(client, "queued.pdf"))["id"]
    delayed = []

    def delay(item_id):
        delayed.append(item_id)
        return type("TaskResult", (), {"id": "celery-task-api"})()

    monkeypatch.setattr(pdf_processing_queue.process_pdf_task, "delay", delay)
    response = await client.post(f"/api/source-files/{source_id}/process/start")
    assert response.status_code == 202
    assert response.json() == {"task_id": "celery-task-api", "source_file_id": source_id, "status": "queued"}
    duplicate = await client.post(f"/api/source-files/{source_id}/process/start")
    assert duplicate.json() == response.json()
    assert delayed == [source_id]


@pytest.mark.asyncio
async def test_get_source_files_with_status_filter(client):
    await upload(client, "new.pdf")
    processed = await upload(client, "processed.pdf")
    async with TestingSessionLocal() as db:
        source = await db.get(SourceFile, processed["id"])
        source.processing_status = "processed"
        await db.commit()
    response = await client.get("/api/source-files", params={"processing_status": "processed"})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [processed["id"]]
    assert "file_path" not in response.json()[0]


@pytest.mark.asyncio
async def test_update_source_file_comment(client):
    source = await upload(client)
    response = await client.patch(f"/api/source-files/{source['id']}", json={"comment": "Reviewed"})
    assert response.status_code == 200
    assert response.json()["comment"] == "Reviewed"
    assert response.json()["processing_status"] == "new"


@pytest.mark.parametrize("field,value", [("file_path", "../private"), ("file_hash", "forged"),
                                         ("processing_status", "processed"), ("processing_task_id", "fake")])
@pytest.mark.asyncio
async def test_update_rejects_service_fields(client, field, value):
    source = await upload(client)
    response = await client.patch(f"/api/source-files/{source['id']}", json={field: value})
    assert response.status_code == 422
    current = await client.get(f"/api/source-files/{source['id']}")
    assert current.json()["processing_status"] == "new"


@pytest.mark.asyncio
async def test_delete_source_file_preserves_managed_pdf(client, tmp_path):
    source = await upload(client)
    paths = list(tmp_path.glob("*.pdf"))
    assert len(paths) == 1
    original = paths[0].read_bytes()
    response = await client.delete(f"/api/source-files/{source['id']}")
    assert response.status_code == 204
    assert (await client.get(f"/api/source-files/{source['id']}")).status_code == 404
    assert paths[0].read_bytes() == original
