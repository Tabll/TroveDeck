"""Storage contracts use isolated SQL plus a stateful HTTP object endpoint."""

import json
import threading
from urllib.parse import quote, unquote
from uuid import uuid4

import httpx
import pytest

from knowledgecenter import storage_migrations
from knowledgecenter.common import Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    Document,
    Library,
    StorageBinding,
    StorageConnection,
    StorageMigration,
    User,
)
from knowledgecenter.object_store import ObjectStore, sha, sign
from knowledgecenter.storage import current, library_key
from knowledgecenter.storage_snapshot import export


def test_real_http_transport_and_loopback_opt_in():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "object_fixture", Path(__file__).resolve().parents[1] / "tools/dev/object_fixture.py"
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    with fixture.server(0) as endpoint:
        thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
        thread.start()
        config = configuration(endpoint=f"http://127.0.0.1:{endpoint.server_port}", allow_private=True)
        credentials = {"access_key": config.pop("access_key"), "secret_key": config.pop("secret_key")}
        store = ObjectStore(config, credentials)
        try:
            for key in ["中文 + 空格.txt", "special&%#.html", "nested/third.md"]:
                raw = ("synthetic content: " + key).encode()
                store.put(key, raw, immutable=True)
                assert store.read(key) == raw
            assert len(store.list()) == 3  # Real HTTP pagination and URL encoding.
            store.delete("中文 + 空格.txt")
            assert len(store.list()) == 2
            config["allow_private"] = False
            with pytest.raises(Problem) as error:
                store.read("nested/third.md")
            assert error.value.code == "invalid_endpoint"
        finally:
            endpoint.shutdown()
            thread.join(timeout=3)


@pytest.fixture
def cloud(monkeypatch):
    objects, requests, uploads = {}, [], {}
    mode = {"offline": False, "corrupt_put": False, "page_size": 2}

    def handle(request):
        requests.append(request)
        if mode["offline"]:
            return httpx.Response(503)
        assert "authorization" in request.headers
        if request.url.host.startswith("synthetic-bucket."):
            key = unquote(request.url.path.lstrip("/"))
            assert request.headers["authorization"].startswith("OSS4-HMAC-SHA256")
        else:
            key = unquote(request.url.path.removeprefix("/synthetic-bucket/"))
            assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256")
        params = request.url.params
        if request.method == "POST" and "uploads" in params:
            token = str(uuid4())
            uploads[token] = {}
            return httpx.Response(200, text=f"<InitiateMultipartUploadResult><UploadId>{token}</UploadId></InitiateMultipartUploadResult>")
        if "uploadId" in params:
            token = params["uploadId"]
            if request.method == "PUT":
                uploads[token][int(params["partNumber"])] = request.content
                return httpx.Response(200, headers={"etag": '"' + sha(request.content) + '"'})
            if request.method == "DELETE":
                uploads.pop(token, None)
                return httpx.Response(204)
            if request.method == "POST":
                if mode.get("complete_error"):
                    return httpx.Response(200, text="<Error><Code>InternalError</Code></Error>")
                objects[key] = b"corrupt" if mode["corrupt_put"] else b"".join(uploads[token][i] for i in sorted(uploads[token]))
                uploads.pop(token)
                if mode.get("complete_disconnect"):
                    raise httpx.ReadError("synthetic disconnect")
                return httpx.Response(200, text="<CompleteMultipartUploadResult/>")
        if request.url.params.get("list-type") == "2":
            prefix = request.url.params["prefix"]
            all_keys = sorted(k for k in objects if k.startswith(prefix))
            start = int(request.url.params.get("continuation-token", "0"))
            keys = all_keys[start : start + mode["page_size"]]
            truncated = len(all_keys) > start + len(keys)
            listing = "".join(
                f"<Contents><Key>{quote(k, safe='/')}</Key><Size>{len(objects[k])}</Size></Contents>"
                for k in keys
            )
            return httpx.Response(
                200,
                text=f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><EncodingType>url</EncodingType><IsTruncated>{str(truncated).lower()}</IsTruncated>{listing}<NextContinuationToken>{start + len(keys)}</NextContinuationToken></ListBucketResult>',
            )
        if request.method == "GET":
            return httpx.Response(200, content=objects[key]) if key in objects else httpx.Response(404)
        if request.method == "PUT":
            if key in objects and (
                request.headers.get("if-none-match") == "*"
                or request.headers.get("x-oss-forbid-overwrite") == "true"
            ):
                return httpx.Response(412)
            objects[key] = b"corrupt" if mode["corrupt_put"] else request.content
            return httpx.Response(200)
        if request.method == "DELETE":
            objects.pop(key, None)
            return httpx.Response(204)
        raise AssertionError(request.method)

    monkeypatch.setattr("knowledgecenter.object_store.transport_for", lambda *a: httpx.MockTransport(handle))
    return objects, mode, requests


def post(client, path, data, *, key=None, status=200, method="POST"):
    response = client.request(
        method, "/api/v1/storage/" + path, json=data, headers={"Idempotency-Key": key or str(uuid4())}
    )
    assert response.status_code == status, response.text
    return response.json()


def configuration(provider="s3", **overrides):
    return {
        "name": "Synthetic object store",
        "provider": provider,
        "endpoint": "https://objects.example.test",
        "region": "cn-hangzhou" if provider == "oss" else "us-east-1",
        "bucket": "synthetic-bucket",
        "prefix": "synthetic-only",
        "access_key": "synthetic-access",
        "secret_key": "synthetic-secret",
        **overrides,
    }


def connect(client, provider="s3"):
    temporary = (
        {"access_key": "STS.synthetic", "session_token": "synthetic-sts-token"} if provider == "oss" else {}
    )
    connection = post(client, "connections", configuration(provider, **temporary))
    assert "secret_key" not in connection and "access_key" not in connection
    return post(client, f"connections/{connection['id']}/test", {"expected_version": connection["version"]})


def begin(client, target):
    state = client.get("/api/v1/storage").json()
    return post(
        client,
        "migrations",
        {"target_id": target, "confirmed": True, "expected_version": state["current"]["version"]},
    )


def until(job_id, target="ready"):
    for _ in range(100):
        storage_migrations.step()
        with transaction() as db:
            row = db.get(StorageMigration, job_id)
            if row.state == target:
                return storage_migrations.public(row)
            assert row.state != "failed", row.error_code
    raise AssertionError("migration did not finish")


def switch(client, job):
    post(
        client,
        "migrations/" + job["id"],
        {"action": "switch", "expected_version": job["version"], "confirmed": True},
    )
    return until(job["id"], "completed")


def make_article(call, read):
    library = read("kb_list_libraries")["items"][0]["id"]
    return call(
        "kb_create_article",
        {"library_id": library, "title": "合成迁移笔记", "body": "<h2>原件</h2><p>保留排版与历史。</p>"},
    ).json()


@pytest.mark.parametrize("provider", ["s3", "oss"])
def test_migration_roundtrip_edit_history_worker_and_snapshot(
    client, user, call, read, cloud, tmp_path, provider
):
    doc = make_article(call, read)
    before = client.get(f"/api/v1/documents/{doc['id']}/original").content
    doc = call(
        "kb_update_article",
        {
            "document_id": doc["id"],
            "expected_hash": doc["content_hash"],
            "title": "更新的标题",
            "body": "<p>更新内容。</p>",
        },
    ).json()
    after = client.get(f"/api/v1/documents/{doc['id']}/original").content
    connection = connect(client, provider)
    if provider == "oss":
        assert all(r.headers.get("x-oss-security-token") == "synthetic-sts-token" for r in cloud[2])
        assert "Credential=STS.synthetic/" in cloud[2][0].headers["authorization"]
    job = begin(client, connection["id"])
    assert (
        call(
            "kb_create_article",
            {"library_id": doc["library_id"], "title": "暂停写入", "body": "<p>暂停</p>"},
            ok=False,
        ).status_code
        == 409
    )
    assert client.get(f"/api/v1/documents/{doc['id']}/original").content == after
    job = until(job["id"])
    assert client.get("/api/v1/storage").json()["current"]["connection_id"] is None
    switch(client, job)
    assert client.get("/api/v1/system/status").json()["storage_mode"] == "object"
    assert client.get(f"/api/v1/documents/{doc['id']}/original").content == after
    with transaction() as db:
        library = db.get(Library, doc["library_id"])
        legacy = settings().source_root / library.directory / doc["source_path"]
        assert legacy.read_bytes() == after
        assert current(db).read(library_key(library, ".versions/" + sha(before) + "/original")) == before
    doc = call(
        "kb_update_article",
        {
            "document_id": doc["id"],
            "expected_hash": doc["content_hash"],
            "title": "云端修改",
            "body": "<p>仅写入对象存储。</p>",
        },
    ).json()
    assert legacy.read_bytes() == after
    token = settings().worker_token_file
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text("synthetic-storage-worker")
    headers = {"Authorization": "Bearer synthetic-storage-worker"}
    listed = client.get("/internal/v1/libraries", headers=headers).json()["items"]
    assert listed[0]["proxied"] and all("secret" not in json.dumps(x) for x in listed)
    scan = client.post("/internal/v1/libraries/" + doc["library_id"] + "/scan", json={}, headers=headers)
    assert scan.status_code == 200 and scan.json().get("files") == 1
    lease = client.post("/internal/v1/jobs/claim", json={}, headers=headers).json()["job"]
    assert lease["proxied"]
    raw = client.post(
        "/internal/v1/jobs/original",
        json={"job_id": lease["id"], "lease_token": lease["lease_token"]},
        headers=headers,
    )
    assert raw.status_code == 200 and sha(raw.content) == doc["content_hash"]
    snapshot = export(tmp_path / "snapshot")
    assert snapshot["storage_mode"] == "object"
    assert (tmp_path / "snapshot" / library.directory / doc["source_path"]).read_bytes() == raw.content
    returning = begin(client, None)
    switch(client, until(returning["id"]))
    assert client.get("/api/v1/system/status").json()["storage_mode"] == "local-pilot"
    assert client.get(f"/api/v1/documents/{doc['id']}/original").content == raw.content
    assert legacy.read_bytes() == after  # Return uses a fresh namespace, preserving the old NAS copy.


def test_pause_resume_cancel_and_idempotency(client, user, call, read, cloud):
    make_article(call, read)
    connection = connect(client)
    state = client.get("/api/v1/storage").json()
    body = {"target_id": connection["id"], "expected_version": state["current"]["version"], "confirmed": True}
    job = post(client, "migrations", body, key="synthetic-start")
    assert post(client, "migrations", body, key="synthetic-start")["id"] == job["id"]
    paused = post(
        client,
        "migrations/" + job["id"],
        {"action": "pause", "expected_version": job["version"], "confirmed": True},
    )
    storage_migrations.step()
    with transaction() as db:
        assert db.get(StorageMigration, job["id"]).state == "paused"
    continued = post(
        client,
        "migrations/" + job["id"],
        {"action": "resume", "expected_version": paused["version"], "confirmed": True},
    )
    assert continued["state"] == "inventory"
    job = until(job["id"])
    count = len(cloud[0])
    post(
        client,
        "migrations/" + job["id"],
        {"action": "cancel", "expected_version": job["version"], "confirmed": True},
    )
    assert len(cloud[0]) == count
    assert client.get("/api/v1/storage").json()["current"]["migration_id"] is None
    assert make_article(call, read)["id"]


def test_concurrent_migration_starts_have_one_winner(client, user, cloud):
    from concurrent.futures import ThreadPoolExecutor

    connection = connect(client)
    state = client.get("/api/v1/storage").json()
    payload = {
        "target_id": connection["id"],
        "expected_version": state["current"]["version"],
        "confirmed": True,
    }

    def start_once():
        return client.post(
            "/api/v1/storage/migrations", json=payload, headers={"Idempotency-Key": str(uuid4())}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: start_once(), range(2)))
    assert sorted(result.status_code for result in results) == [200, 409]
    state = client.get("/api/v1/storage").json()
    assert len(state["migrations"]) == 1
    assert state["current"]["migration_id"] == state["migrations"][0]["id"]


def test_failed_copy_resumes_and_never_activates_corrupt_or_offline_target(client, user, call, read, cloud):
    doc = make_article(call, read)
    connection = connect(client)
    job = begin(client, connection["id"])
    cloud[1]["offline"] = True
    storage_migrations.step()
    with transaction() as db:
        row = db.get(StorageMigration, job["id"])
        assert row.state == "failed"
        version = row.version
        assert db.get(StorageBinding, "originals").connection_id is None
    cloud[1]["offline"] = False
    post(
        client,
        "migrations/" + job["id"],
        {"action": "resume", "expected_version": version, "confirmed": True},
    )
    job = until(job["id"])
    with transaction() as db:
        library = db.get(Library, doc["library_id"])
        source = settings().source_root / library.directory / doc["source_path"]
        source.write_bytes(b"external change")
    post(
        client,
        "migrations/" + job["id"],
        {"action": "switch", "expected_version": job["version"], "confirmed": True},
    )
    for _ in range(20):
        storage_migrations.step()
    with transaction() as db:
        assert db.get(StorageMigration, job["id"]).state == "failed"
        assert db.get(StorageBinding, "originals").connection_id is None


def test_configuration_admin_secret_envelope_origin_change_and_csrf(client, user, cloud):
    connection = connect(client)
    with transaction(vault=True) as db:
        stored = db.get(StorageConnection, connection["id"])
        assert b"synthetic-secret" not in stored.ciphertext
        assert "synthetic-secret" not in json.dumps(stored.config)
    changed = configuration(endpoint="https://different.example.test", expected_version=connection["version"])
    changed.pop("access_key")
    changed.pop("secret_key")
    post(client, "connections/" + connection["id"], changed, method="PUT", status=422)
    response = client.post("/api/v1/storage/connections", json=configuration(), headers={"X-CSRF-Token": ""})
    assert response.status_code == 403
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.get("/api/v1/storage").status_code == 403
    post(client, "connections", configuration(), status=403)


def test_probe_corruption_and_traversal_never_pass(cloud):
    store = ObjectStore(configuration(), {"access_key": "synthetic-access", "secret_key": "synthetic-secret"})
    cloud[1]["corrupt_put"] = True
    with pytest.raises(Problem, match="摘要"):
        store.put("test.txt", b"expected")
    count = len(cloud[2])
    with pytest.raises(Problem):
        store.read("../outside.txt")
    assert len(cloud[2]) == count


def test_s3_signer_matches_published_aws_vector():
    # Public AWS S3 example, never a real account credential. gitleaks:allow
    credentials = {
        "access_key": "AKIAIOSFODNN7EXAMPLE",
        "secret_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    }  # gitleaks:allow
    headers = sign(
        "GET",
        "/test.txt",
        "",
        {"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9", "x-amz-content-sha256": sha(b"")},
        credentials,
        "s3",
        "us-east-1",
        "examplebucket",
        "20130524T000000Z",
    )
    assert headers["authorization"].endswith(
        "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )


def test_object_lifecycle_offline_scan_and_active_location_protection(
    client, user, call, read, cloud, monkeypatch
):
    from knowledgecenter import document_trash

    doc = make_article(call, read)
    connection = connect(client)
    job = begin(client, connection["id"])
    switch(client, until(job["id"]))
    changed = configuration(endpoint="https://other.example.test", expected_version=connection["version"])
    post(client, "connections/" + connection["id"], changed, method="PUT", status=409)

    def change(row):
        return {
            "document_id": row["id"],
            "expected_version": row["lifecycle_version"],
            "expected_hash": row["content_hash"],
        }

    trashed = call("kb_trash_document", change(doc)).json()
    cloud[1]["offline"] = True
    assert call("kb_restore_document", change(trashed), ok=False).status_code == 503
    with transaction() as db:
        row = db.get(Document, doc["id"])
        assert row.trashed_at and row.missing_scans == 0
    cloud[1]["offline"] = False
    restored = call("kb_restore_document", change(trashed)).json()
    assert restored["id"] == doc["id"]
    trashed = call("kb_trash_document", change(restored)).json()
    monkeypatch.setattr(document_trash, "erase_vectors", lambda _: None)
    call("kb_purge_document", {**change(trashed), "confirmed": True})
    document_trash.process_purge(doc["id"])
    with transaction() as db:
        assert db.get(Document, doc["id"]) is None
        lib = db.get(Library, doc["library_id"])
        assert current(db).read(library_key(lib, doc["source_path"]), missing=True) is None
        assert (settings().source_root / lib.directory / doc["source_path"]).is_file()


def test_corrupt_copy_and_changed_binding_cannot_switch(client, user, call, read, cloud):
    make_article(call, read)
    connection = connect(client)
    job = begin(client, connection["id"])
    storage_migrations.step()
    cloud[1]["corrupt_put"] = True
    storage_migrations.step()
    with transaction() as db:
        row = db.get(StorageMigration, job["id"])
        assert row.state == "failed" and row.error_code == "storage_integrity"
        assert db.get(StorageBinding, "originals").connection_id is None
    post(
        client,
        "migrations/" + job["id"],
        {"action": "switch", "expected_version": row.version, "confirmed": True},
        status=409,
    )


def test_credentials_rotate_with_vault_and_restore_detaches_cloud(
    client, user, call, read, cloud, tmp_path, monkeypatch
):
    from knowledgecenter import restore, vault_ops
    from knowledgecenter.storage_config import connection_store

    connection = connect(client)
    with transaction(vault=True) as db:
        before = db.get(StorageConnection, connection["id"]).ciphertext
        vault_ops.rotate_vault_key(db, user, tmp_path / "recovery.json")
    with transaction(vault=True) as db:
        assert db.get(StorageConnection, connection["id"]).ciphertext != before
    assert connection_store(connection["id"]).credentials["secret_key"] == "synthetic-secret"
    job = begin(client, connection["id"])
    # An isolated restore must discard both cloud bindings and pending actions.
    monkeypatch.setattr(settings(), "environment", "restore")
    from types import SimpleNamespace

    real_engine = restore.engine

    class RestoreEngine:
        url = SimpleNamespace(database="kc_restore_synthetic")

    monkeypatch.setattr(restore, "engine", lambda: RestoreEngine())
    real_inspect = restore.inspect
    monkeypatch.setattr(
        restore,
        "inspect",
        lambda value: (
            real_inspect(real_engine()) if isinstance(value, RestoreEngine) else real_inspect(value)
        ),
    )
    restore.fence_restored_work()
    with transaction() as db:
        binding = db.get(StorageBinding, "originals")
        assert not binding.connection_id and not binding.namespace and not binding.migration_id
        assert db.get(StorageMigration, job["id"]).state == "cancelled"
    with transaction(vault=True) as db:
        assert db.get(StorageConnection, connection["id"]).tested_version is None


def test_object_list_fails_on_repeated_page_or_outside_namespace(monkeypatch):
    store = ObjectStore(configuration(), {"access_key": "synthetic-access", "secret_key": "synthetic-secret"})
    for body in [
        "<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>repeat</NextContinuationToken></ListBucketResult>",
        "<ListBucketResult><IsTruncated>false</IsTruncated><Contents><Key>other-project/private</Key><Size>1</Size></Contents></ListBucketResult>",
        '<!DOCTYPE a [<!ENTITY x "test">]><ListBucketResult/>',
    ]:
        monkeypatch.setattr(
            "knowledgecenter.object_store.transport_for",
            lambda *a: httpx.MockTransport(lambda r: httpx.Response(200, text=body)),
        )
        with pytest.raises(Problem):
            store.list()

    requests = []

    def empty_page(request):
        requests.append(request)
        assert len(requests) == 1  # A fresh token cannot make empty pagination unbounded.
        return httpx.Response(
            200,
            text=f"<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>{uuid4()}</NextContinuationToken></ListBucketResult>",
        )

    monkeypatch.setattr(
        "knowledgecenter.object_store.transport_for", lambda *a: httpx.MockTransport(empty_page)
    )
    with pytest.raises(Problem) as error:
        store.list()
    assert error.value.code == "storage_inventory_invalid"


def test_oss_signer_matches_official_sdk_vector():
    # Alibaba SDK tests/unit/signer/test_v4.py::test_auth_header_with_additional_headers.
    # Public synthetic ak/sk vector; validates encoded paths/query and optional headers.
    from datetime import UTC, datetime

    from knowledgecenter.object_store import canonical_query

    query = canonical_query(
        {
            "param1": "value1",
            "+param1": "value3",
            "|param1": "value4",
            "+param2": "",
            "|param2": "",
            "param2": "",
        },
        "oss",
    )
    headers = sign(
        "PUT",
        "/1234%2B-/123/1.txt",
        query,
        {
            "x-oss-head1": "value",
            "abc": "value",
            "ZAbc": "value",
            "XYZ": "value",
            "content-type": "text/plain",
        },
        {"access_key": "ak", "secret_key": "sk"},
        "oss",
        "cn-hangzhou",
        "bucket",
        datetime.fromtimestamp(1702747512, UTC).strftime("%Y%m%dT%H%M%SZ"),
        additional=("abc", "zabc"),
    )
    assert headers["authorization"].endswith(
        "4a4183c187c07c8947db7620deb0a6b38d9fbdd34187b6dbaccb316fa251212f"
    )
