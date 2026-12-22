"""Exercise the service/worker boundary when NAS disappears, using isolated CI data."""

import hashlib
from uuid import uuid4

from sqlalchemy import func, select

from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import Document, Library


def test_nas_missing_mount_rejects_writes_and_healthy_scan_cannot_delete(client, call, read, monkeypatch):
    library_id = read("kb_list_libraries")["items"][0]["id"]
    payload = b"NAS boundary regression"
    filename = uuid4().hex + ".txt"
    result = client.post(
        f"/api/v1/libraries/{library_id}/upload",
        files={"file": (filename, payload)},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 200
    document_id = result.json()["id"]
    with transaction() as db:
        library = db.get(Library, library_id)
        library.online = True
        source_id, directory = library.source_id, library.directory
        generation = library.scan_generation
        count = db.scalar(select(func.count()).select_from(Library))
    root = settings().source_root / directory
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    identity = str(uuid4())
    # Even a copied storage marker must not turn a local fallback into a valid NAS.
    marker = settings().source_root / ".kb-storage-id"
    marker.write_text(identity)
    monkeypatch.setattr(settings(), "storage_mode", "nas")
    monkeypatch.setattr(settings(), "source_storage_id", identity)
    result = call("kb_create_library", {"name": "Must not create while offline"}, ok=False)
    assert result.status_code == 503
    import pytest

    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Problem

    with pytest.raises(Problem, match="NAS"):
        create_user("offline-owner", "synthetic-offline-password")
    result = client.post(
        f"/api/v1/libraries/{library_id}/upload",
        files={"file": ("offline.txt", b"must not publish")},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 503
    assert client.get(f"/api/v1/documents/{document_id}/original").status_code == 503
    token_path = settings().worker_token_file
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text("synthetic-nas-worker-token")
    headers = {"Authorization": "Bearer synthetic-nas-worker-token"}
    for _ in range(4):
        response = client.post(
            "/internal/v1/scan",
            headers=headers,
            json={
                "scan_id": str(uuid4()),
                "library_id": library_id,
                "source_id": source_id,
                "healthy": True,
                "files": [],
                "scan_generation": generation,
            },
        )
        assert response.json()["paused"]
    with transaction() as db:
        doc = db.get(Document, document_id)
        assert doc.deleted_at is None and doc.missing_scans == 0
        assert db.scalar(select(func.count()).select_from(Library)) == count
    assert {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()} == before
    assert client.get("/api/v1/system/status").json()["source_available"] is False
    # Restoring the storage check resumes the same document; no new identity is created.
    monkeypatch.setattr("knowledgecenter.knowledge.require_nas_mount", lambda *args: None)
    monkeypatch.setattr("knowledgecenter.storage.require_nas_mount", lambda *args: None)
    response = client.post(
        "/internal/v1/scan",
        headers=headers,
        json={
            "scan_id": str(uuid4()),
            "library_id": library_id,
            "source_id": source_id,
            "scan_generation": generation,
            "healthy": True,
            "files": [
                {"path": filename, "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
            ],
        },
    )
    assert response.status_code == 200 and not response.json().get("paused")
    assert client.get(f"/api/v1/documents/{document_id}/original").content == payload
    marker.unlink()


def test_worker_reports_offline_instead_of_empty_healthy_scan(monkeypatch, tmp_path):
    from knowledgecenter import worker
    from knowledgecenter.common import Problem

    monkeypatch.setattr(settings(), "source_root", tmp_path)
    messages = []

    def fake_call(path, data=None, method="POST"):
        if path == "libraries":
            return {
                "items": [
                    {"id": "library", "directory": "source", "source_id": "identity", "scan_generation": 0}
                ]
            }
        messages.append(data)
        return {"ok": True}

    monkeypatch.setattr(worker, "call", fake_call)

    def offline():
        raise Problem("source_offline", "Offline", 503)

    monkeypatch.setattr(worker, "check_source", offline)
    worker.scan()
    assert len(messages) == 1 and not messages[0]["healthy"] and messages[0]["files"] == []
