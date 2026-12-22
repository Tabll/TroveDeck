import asyncio
import base64
import io
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from PIL import Image
from qdrant_client import QdrantClient
from sqlalchemy import select

from knowledgecenter import embedding, embedding_config, embedding_provider, knowledge, worker
from knowledgecenter.common import Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    Document,
    EmbeddingBinding,
    EmbeddingMigration,
    EmbeddingProfile,
    Job,
    Library,
    User,
    now,
)


def png():
    stream = io.BytesIO()
    Image.new("RGB", (224, 224), (100, 150, 50)).save(stream, "PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


def profile_data(**changes):
    return {
        "name": "Synthetic embedding",
        "protocol": "openai",
        "endpoint": "https://embedding.example/v1/embeddings",
        "model": "synthetic-text",
        "dimensions": 32,
        "api_key": "synthetic-embedding-key",
        **changes,
    }


def post(client, path, body=None, *, method="POST", key=None, status=200):
    result = client.request(
        method, "/api/v1/embedding/" + path, json=body or {}, headers={"Idempotency-Key": key or str(uuid4())}
    )
    assert result.status_code == status, result.text
    return result.json()


def snapshot(client):
    result = client.get("/api/v1/embedding")
    assert result.status_code == 200, result.text
    return result.json()


def create_profile(client, **changes):
    result = post(client, "profiles", profile_data(**changes))
    return post(client, f"profiles/{result['id']}/test", {"expected_version": result["version"]})


def start(client, profile_id):
    return post(
        client,
        "migrations",
        {"target_id": profile_id, "expected_version": snapshot(client)["version"], "confirmed": True},
    )


def decision(client, job, action, *, status=200):
    return post(
        client,
        f"migrations/{job['id']}",
        {"action": action, "expected_version": job["version"], "confirmed": True},
        status=status,
    )


@pytest.fixture
def runtime(client, user, monkeypatch):
    index = QdrantClient(":memory:")
    monkeypatch.setattr(knowledge, "qdrant", lambda: index)
    sent = []

    def fake_embed(target, items, purpose="document", *, owner_id=None, reference=None):
        assert owner_id == user
        sent.append((target, items, purpose))
        return {
            "vectors": [
                {
                    "dense": [1.0] + [0.0] * (target["dimensions"] - 1),
                    **({"sparse": {"indices": [1], "values": [1.0]}} if target["sparse"] else {}),
                }
                for _ in items
            ],
            "usage": {"input_tokens": 5 * len(items)},
        }

    monkeypatch.setattr(embedding_provider, "embed", fake_embed)

    async def probe(config, secret, items, purpose):
        assert secret == "synthetic-embedding-key"
        return {"vectors": [{"dense": [1.0] * config["dimensions"]} for _ in items], "usage": {}}

    monkeypatch.setattr(embedding_provider, "cloud_embed", probe)
    path = settings().worker_token_file
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("synthetic-embedding-worker")
    headers = {"Authorization": "Bearer synthetic-embedding-worker"}

    def worker_call(path, data=None):
        result = (
            client.get("/internal/v1/" + path, headers=headers)
            if data is None
            else client.post("/internal/v1/" + path, json=data, headers=headers)
        )
        if result.is_error:
            raise Problem(result.json()["error"]["code"], "synthetic failure", result.status_code)
        return result.json()

    monkeypatch.setattr(worker, "call", worker_call)
    yield index, sent, headers, worker_call
    index.close()


def seed(client, runtime, name="example.txt"):
    with transaction() as db:
        library = db.scalar(select(Library))
        library.online = True
        library_id = library.id
    response = client.post(
        f"/api/v1/libraries/{library_id}/upload",
        files={"file": (name, b"Synthetic knowledge about gardens and green trees.")},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 200, response.text
    doc = response.json()
    index, _, _, call = runtime
    job = call("jobs/claim", {})["job"]
    assert job
    worker.process(job, index)
    with transaction() as db:
        assert db.get(Job, job["id"]).state == "done"
    return doc


def test_admin_profiles_encrypt_secrets_and_require_csrf(client, user):
    body = profile_data()
    first = post(client, "profiles", body, key="embedding-save")
    assert post(client, "profiles", body, key="embedding-save")["id"] == first["id"]
    assert "synthetic-embedding-key" not in str(snapshot(client))
    with transaction(vault=True) as db:
        row = db.get(EmbeddingProfile, first["id"])
        assert b"synthetic-embedding-key" not in row.ciphertext
        assert embedding_config.decrypt(db, row) == "synthetic-embedding-key"
    post(
        client,
        "migrations",
        {"target_id": first["id"], "expected_version": snapshot(client)["version"], "confirmed": True},
        status=409,
    )
    post(client, "profiles", profile_data(supports_images=True), status=422)
    post(client, "profiles", profile_data(endpoint="http://example.com/embeddings"), status=422)
    assert (
        client.post("/api/v1/embedding/profiles", json=body, headers={"X-CSRF-Token": "wrong"}).status_code
        == 403
    )
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.get("/api/v1/embedding").status_code == 403


def test_cloud_migration_keeps_queries_old_until_atomic_switch(client, user, runtime):
    doc = seed(client, runtime)
    profile = create_profile(client)
    before = snapshot(client)["current"]
    migration = start(client, profile["id"])
    assert migration["state"] == "running" and migration["total"] == 1
    assert snapshot(client)["current"] == before
    upload = client.post(
        f"/api/v1/libraries/{doc['library_id']}/upload",
        files={"file": ("blocked.txt", b"blocked")},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert upload.status_code == 409 and upload.json()["error"]["code"] == "embedding_migrating"
    index, sent, _, call = runtime
    query = client.get("/api/v1/query/kb_search", params={"params": '{"query":"gardens"}'})
    assert query.status_code == 200 and sent[-1][0]["profile_id"] is None
    job = call("jobs/claim", {})["job"]
    assert job["embedding"]["profile_id"] == profile["id"] and "api_key" not in str(job)
    worker.process(job, index)
    with transaction() as db:
        assert db.get(Document, doc["id"]).active_revision == embedding.revision_for(
            doc["content_hash"], before
        )
    ready = snapshot(client)["migrations"][0]
    assert ready["state"] == "ready" and ready["completed"] == 1 and ready["usage"]["input_tokens"] == 5
    decision(client, ready, "switch")
    current = snapshot(client)["current"]
    assert current["profile_id"] == profile["id"] and current["dimensions"] == 32
    query = client.get("/api/v1/query/kb_search", params={"params": '{"query":"gardens"}'})
    assert query.status_code == 200 and query.json()["mode"] == "semantic" and len(query.json()["items"]) == 1
    assert sent[-1][0]["collection"] == current["collection"]
    assert index.collection_exists(before["collection"])
    # Returning to the same local model is a new shadow rebuild, never an unsafe old snapshot rollback.
    migration = start(client, None)
    worker.process(call("jobs/claim", {})["job"], index)
    decision(client, snapshot(client)["migrations"][0], "switch")
    assert snapshot(client)["current"]["profile_id"] is None
    assert snapshot(client)["current"]["collection"] != before["collection"]


def test_pause_fences_old_lease_resume_and_cancel_preserve_active(client, user, runtime):
    seed(client, runtime)
    profile = create_profile(client)
    before = snapshot(client)["current"]
    migration = start(client, profile["id"])
    _, _, headers, call = runtime
    old = call("jobs/claim", {})["job"]
    paused = decision(client, migration, "pause")
    lease = {"job_id": old["id"], "lease_token": old["lease_token"]}
    assert client.post("/internal/v1/jobs/renew", json=lease, headers=headers).status_code == 409
    assert call("jobs/claim", {})["job"] is None
    resumed = decision(client, paused, "resume")
    fresh = call("jobs/claim", {})["job"]
    assert fresh["lease_token"] != old["lease_token"]
    decision(client, resumed, "cancel")
    assert (
        client.post(
            "/internal/v1/jobs/renew",
            json={"job_id": fresh["id"], "lease_token": fresh["lease_token"]},
            headers=headers,
        ).status_code
        == 409
    )
    assert snapshot(client)["current"] == before and snapshot(client)["migration_id"] is None


def test_source_change_and_incomplete_index_block_switch(client, user, runtime):
    doc = seed(client, runtime)
    profile = create_profile(client)
    start(client, profile["id"])
    index, _, _, call = runtime
    worker.process(call("jobs/claim", {})["job"], index)
    ready = snapshot(client)["migrations"][0]
    with transaction() as db:
        row = db.get(Document, doc["id"])
        row.lifecycle_version += 1
    decision(client, ready, "switch", status=409)
    with transaction() as db:
        db.get(Document, doc["id"]).lifecycle_version -= 1
    index.delete_collection(ready["destination"]["collection"])
    decision(client, ready, "switch", status=409)
    assert snapshot(client)["current"]["profile_id"] is None
    decision(client, ready, "cancel")


def test_failed_rebuild_does_not_change_document_and_can_retry(client, user, runtime):
    doc = seed(client, runtime)
    profile = create_profile(client)
    migration = start(client, profile["id"])
    index, _, _, call = runtime
    job = call("jobs/claim", {})["job"]
    call(
        "jobs/fail",
        {"job_id": job["id"], "lease_token": job["lease_token"], "code": "embedding_rate_limited"},
    )
    failed = snapshot(client)["migrations"][0]
    assert failed["state"] == "failed" and failed["failures"][0]["code"] == "embedding_rate_limited"
    with transaction() as db:
        assert db.get(Document, doc["id"]).status == "ready"
    decision(client, failed, "resume")
    worker.process(call("jobs/claim", {})["job"], index)
    assert snapshot(client)["migrations"][0]["state"] == "ready"
    assert (
        migration["destination"]["collection"]
        == snapshot(client)["migrations"][0]["destination"]["collection"]
    )


def test_migration_rechecks_source_despite_stale_offline_scan(client, user, runtime):
    doc = seed(client, runtime)
    profile = create_profile(client)
    with transaction() as db:
        db.get(Library, doc["library_id"]).online = False
    start(client, profile["id"])
    job = runtime[3]("jobs/claim", {})["job"]
    assert job is not None
    worker.process(job, runtime[0])
    assert snapshot(client)["migrations"][0]["state"] == "ready"


def test_expired_cloud_job_requires_explicit_retry(client, user, runtime):
    seed(client, runtime)
    profile = create_profile(client)
    start(client, profile["id"])
    call = runtime[3]
    job = call("jobs/claim", {})["job"]
    with transaction() as db:
        db.get(Job, job["id"]).lease_until = now() - timedelta(seconds=1)
    assert call("jobs/claim", {})["job"] is None
    assert snapshot(client)["migrations"][0]["state"] == "failed"


def test_restore_disables_cloud_and_cancels_migration(client, user, runtime, monkeypatch):
    from types import SimpleNamespace

    from knowledgecenter import restore

    seed(client, runtime)
    profile = create_profile(client)
    start(client, profile["id"])
    runtime[3]("jobs/claim", {})
    monkeypatch.setattr(settings(), "environment", "restore")
    real_engine, real_inspect = restore.engine, restore.inspect

    class RestoreEngine:
        url = SimpleNamespace(database="kc_restore_embedding_synthetic")

    monkeypatch.setattr(restore, "engine", lambda: RestoreEngine())
    monkeypatch.setattr(
        restore,
        "inspect",
        lambda value: (
            real_inspect(real_engine()) if isinstance(value, RestoreEngine) else real_inspect(value)
        ),
    )
    restore.fence_restored_work()
    with transaction() as db:
        binding = db.get(EmbeddingBinding, "knowledge")
        assert not binding.cloud_enabled and binding.migration_id is None
        assert db.scalar(select(EmbeddingMigration)).state == "cancelled"
        assert not list(db.scalars(select(Job).where(Job.state == "running")))
    with transaction(vault=True) as db:
        assert db.get(EmbeddingProfile, profile["id"]).tested_version is None


@pytest.mark.parametrize("protocol", ["openai", "dashscope", "jina"])
def test_protocol_payloads_task_dimensions_and_order(protocol, monkeypatch):
    received = []
    image = png()

    def handler(request):
        import json

        body = json.loads(request.content)
        received.append(body)
        assert request.headers["authorization"] == "Bearer synthetic-embedding-key"
        inputs = body["input"]["contents"] if protocol == "dashscope" else body["input"]
        rows = [{"index": i, "embedding": [float(i + 1)] * 32} for i in reversed(range(len(inputs)))]
        return httpx.Response(
            200,
            json={
                **({"output": {"embeddings": rows}} if protocol == "dashscope" else {"data": rows}),
                "usage": {"input_tokens": 12, "secret": "must-not-persist"},
            },
        )

    async def client_for(connection):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(embedding_provider, "client_for", client_for)
    config = profile_data(
        protocol=protocol,
        supports_images=protocol != "openai",
        send_dimensions=True,
        query_task="retrieval.query",
        document_task="retrieval.passage",
    )
    items = [{"text": "one"}, {"text": "two"}] if protocol == "openai" else [{"image": image}]
    output = asyncio.run(embedding_provider.cloud_embed(config, config["api_key"], items, "query"))
    assert output["vectors"][0]["dense"][0] == 1 and output["usage"] == {"input_tokens": 12}
    body = received[0]
    if protocol == "openai":
        assert body["input"] == ["one", "two"] and body["dimensions"] == 32 and "task" not in body
    elif protocol == "dashscope":
        assert body["input"]["contents"][0]["image"] == image and body["parameters"]["dimension"] == 32
        assert body["parameters"]["instruct"] == "retrieval.query"
    else:
        assert body["input"][0]["image"] == image.split(",", 1)[1] and body["task"] == "retrieval.query"


@pytest.mark.parametrize(
    "payload,code",
    [
        ({"data": [{"index": 0, "embedding": [1.0] * 31}]}, "embedding_dimension_mismatch"),
        ({"data": [{"index": 1, "embedding": [1.0] * 32}]}, "embedding_invalid_response"),
        ({"data": [{"index": 0, "embedding": [0.0] * 32}]}, "embedding_dimension_mismatch"),
        ({"data": [None]}, "embedding_invalid_response"),
        ({"data": ["invalid"]}, "embedding_invalid_response"),
        (None, "embedding_invalid_response"),
    ],
)
def test_invalid_provider_vectors_are_rejected(payload, code, monkeypatch):
    async def client_for(connection):
        return httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))

    monkeypatch.setattr(embedding_provider, "client_for", client_for)
    with pytest.raises(Problem) as error:
        asyncio.run(
            embedding_provider.cloud_embed(
                profile_data(supports_images=False, send_dimensions=False),
                "synthetic",
                [{"text": "test"}],
                "query",
            )
        )
    assert error.value.code == code


def test_usage_and_sparse_payloads_are_bounded():
    assert embedding_provider.usage_fields(None) == {}
    assert embedding_provider.usage_fields(["not counters"]) == {}
    with pytest.raises(Problem):
        embedding_provider.validate_vectors(
            [{"dense": [1.0] * 32, "sparse": {"indices": [[]], "values": [1.0]}}],
            1,
            32,
            sparse=True,
        )


def test_pdf_text_scanned_page_and_encrypted_input(tmp_path, monkeypatch):
    import pymupdf
    import pytesseract

    from knowledgecenter.parsers import parse

    def ocr(image, *, lang, timeout):
        assert image.mode == "RGB" and image.size == (600, 300)
        assert lang == "chi_sim+eng" and timeout == 120
        return "Scanned second page"

    monkeypatch.setattr(pytesseract, "image_to_string", ocr)
    path, locked = tmp_path / "two.pdf", tmp_path / "locked.pdf"
    with pymupdf.open() as document:
        page = document.new_page(width=400, height=200)
        page.insert_text((20, 40), "A searchable first page of text")
        pixels = page.get_pixmap().tobytes("png")
        scan = document.new_page(width=400, height=200)
        scan.insert_image(scan.rect, stream=pixels)
        document.save(path)
        document.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="synthetic")
    assert [(row["location"]["page_start"], row["text"]) for row in parse(path)] == [
        (1, "A searchable first page of text"), (2, "Scanned second page")
    ]
    with pytest.raises(Problem) as error:
        parse(locked)
    assert error.value.code == "encrypted_document"


def test_visual_pixels_inline_html_pdf_and_sensitive_quarantine(tmp_path, monkeypatch):
    import pymupdf
    import pytesseract

    from knowledgecenter.embedding_images import validate_image, visual_chunks

    monkeypatch.setattr(pytesseract, "image_to_string", lambda *a, **k: "")
    raw = png()
    path = tmp_path / "article.html"
    path.write_text('<p>Garden</p><img alt="A garden" src="' + raw + '">')
    chunks = visual_chunks(path)
    assert len(chunks) == 1 and chunks[0]["location"]["modality"] == "image"
    assert validate_image(chunks[0]["image"])
    pdf_path = tmp_path / "page.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((30, 40), "Garden")
    document.save(pdf_path)
    document.close()
    assert visual_chunks(pdf_path)[0]["location"]["page_start"] == 1
    path.write_text('<img src="http://127.0.0.1/private.png">')
    with pytest.raises(Problem, match="外链"):
        visual_chunks(path)
    path.write_text('<img src="' + raw + '">')
    monkeypatch.setattr(pytesseract, "image_to_string", lambda *a, **k: "api_key: synthetic-secret-value")
    with pytest.raises(Problem) as error:
        visual_chunks(path)
    assert error.value.code == "quarantined_sensitive"


def test_model_profile_identity_is_stable_across_credential_rotation(client, user, runtime):
    profile = create_profile(client)
    with transaction(vault=True) as db:
        before = embedding_config.descriptor(db.get(EmbeddingProfile, profile["id"]))
    post(
        client,
        f"profiles/{profile['id']}/credentials",
        {"expected_version": 1, "api_key": "synthetic-new-key"},
        method="PUT",
    )
    with transaction(vault=True) as db:
        row = db.get(EmbeddingProfile, profile["id"])
        assert before == embedding_config.descriptor(row)
        assert row.tested_version is None and row.version == 2
    with pytest.raises(Problem) as error:
        embedding_config.runtime_profile(before)
    assert error.value.code == "embedding_not_tested"


def test_embedding_credentials_follow_vault_rotation(client, user, tmp_path):
    from knowledgecenter.vault_ops import rotate_vault_key

    profile = post(client, "profiles", profile_data())
    with transaction(vault=True) as db:
        before = db.get(EmbeddingProfile, profile["id"]).key_id
        rotation = rotate_vault_key(db, user, tmp_path / "recovery.json")
    with transaction(vault=True) as db:
        row = db.get(EmbeddingProfile, profile["id"])
        assert row.key_id == rotation["key_id"] and row.key_id != before
        assert embedding_config.decrypt(db, row) == "synthetic-embedding-key"
