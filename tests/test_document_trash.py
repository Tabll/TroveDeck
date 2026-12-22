"""Trash/restore/purge contracts against an isolated PostgreSQL database and index."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from sqlalchemy import func, select

from knowledgecenter import document_trash
from knowledgecenter.actions import invoke
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import Audit, Chunk, Document, Job, Library, Revision, now


def change(doc):
    return {
        "document_id": doc["id"],
        "expected_version": doc["lifecycle_version"],
        "expected_hash": doc["content_hash"],
    }


def article(call, read, **overrides):
    library = read("kb_list_libraries")["items"][0]["id"]
    return call(
        "kb_create_article",
        {
            "library_id": library,
            "title": "合成回收站文章",
            "body": "<h2>可恢复的正文</h2><p>合成验证，不是用户资料。</p>",
            **overrides,
        },
    ).json()


def original(doc):
    with transaction() as db:
        library = db.get(Library, doc["library_id"])
        return settings().source_root / library.directory / doc["source_path"]


def scan_payload(doc):
    with transaction() as db:
        lib = db.get(Library, doc["library_id"])
        return {
            "scan_id": str(uuid4()),
            "library_id": lib.id,
            "source_id": lib.source_id,
            "scan_generation": lib.scan_generation,
            "healthy": True,
            "files": [{"path": doc["source_path"], "size": doc["byte_size"], "sha256": doc["content_hash"]}],
        }


def worker_headers():
    path = settings().worker_token_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("synthetic-trash-worker-token")
    return {"Authorization": "Bearer synthetic-trash-worker-token"}


def query_raw(client, name, payload):
    return client.get("/api/v1/query/" + name, params={"params": json.dumps(payload)})


@pytest.fixture
def vectors(monkeypatch):
    client = QdrantClient(":memory:")
    for name in ("active", "old-model"):
        client.create_collection(name, vectors_config=qm.VectorParams(size=2, distance=qm.Distance.COSINE))
    real_close = client.close
    monkeypatch.setattr(client, "close", lambda: None)
    monkeypatch.setattr(document_trash, "qdrant", lambda: client)
    yield client
    real_close()


def test_trash_hides_all_normal_reads_and_restore_keeps_identity_versions_links(
    client, call, read, monkeypatch
):
    doc = article(call, read)
    raw = original(doc).read_bytes()
    revision, chunk = "a" * 64, str(uuid4())
    with transaction() as db:
        row = db.get(Document, doc["id"])
        row.active_revision, row.status = revision, "ready"
        db.add(
            Revision(
                document_id=row.id,
                revision=revision,
                content_hash=row.content_hash,
                parser_version="test",
                model_revision="test",
                chunk_count=1,
            )
        )
        db.add(
            Chunk(
                id=chunk,
                document_id=row.id,
                revision=revision,
                position=0,
                text="可恢复的正文",
                location={"paragraph": 1},
            )
        )
    list_id = read("todo_list_lists")["items"][0]["id"]
    item = call("todo_from_document", {"list_id": list_id, "document_id": doc["id"]}).json()
    moved = call("kb_trash_document", change(doc), key="trash-once").json()
    assert call("kb_trash_document", change(doc), key="trash-once").json() == moved
    assert moved["status"] == "trashed" and moved["lifecycle_version"] == 2
    assert original(doc).read_bytes() == raw
    assert read("kb_list_documents")["total"] == 0
    assert read("kb_list_trash")["items"][0]["id"] == doc["id"]
    assert read("link_list", {"item_id": item["id"]})["items"] == []
    for name, payload in [
        ("kb_read_document", {"document_id": doc["id"]}),
        ("kb_read_article", {"document_id": doc["id"]}),
        ("kb_read_chunk", {"chunk_id": chunk, "revision": revision}),
    ]:
        assert query_raw(client, name, payload).status_code == 404
    assert client.get(f"/api/v1/documents/{doc['id']}/original").status_code == 404
    assert call("kb_retry_document", {"document_id": doc["id"]}, ok=False).status_code == 404
    monkeypatch.setattr(
        "knowledgecenter.embedding_provider.httpx.post", lambda *a, **k: (_ for _ in ()).throw(OSError())
    )
    assert read("kb_search", {"query": "可恢复"})["items"] == []
    preview = read("kb_read_trashed_document", {"document_id": doc["id"]})
    assert "可恢复" in preview["article"]["body"] and preview["items"][0]["chunk_id"] == chunk
    restored = call("kb_restore_document", change(moved), key="restore-once").json()
    assert call("kb_restore_document", change(moved), key="restore-once").json() == restored
    assert restored["id"] == doc["id"] and restored["active_revision"] == revision
    assert restored["lifecycle_version"] == 3 and restored["trashed_at"] is None
    assert read("kb_list_trash")["total"] == 0
    assert read("kb_read_document", {"document_id": doc["id"], "revision": revision})["items"]
    assert read("link_list", {"item_id": item["id"]})["items"]
    # An old page must not trash a document after a restore with identical content.
    assert call("kb_trash_document", change(doc), ok=False).status_code == 409


def test_scans_cannot_resurrect_trash_or_apply_pre_lifecycle_snapshot(client, call, read):
    doc = article(call, read)
    old_scan, headers = scan_payload(doc), worker_headers()
    moved = call("kb_trash_document", change(doc)).json()
    assert client.post("/internal/v1/scan", json=old_scan, headers=headers).json()["stale"]
    current_scan = scan_payload(doc)
    assert client.post("/internal/v1/scan", json=current_scan, headers=headers).json()["files"] == 1
    assert read("kb_list_documents")["items"] == []
    assert read("kb_list_trash")["items"][0]["content_hash"] == doc["content_hash"]
    assert client.post("/internal/v1/jobs/claim", json={}, headers=headers).json()["job"] is None
    # A unique NAS rename preserves the explicit trash decision too.
    renamed = original(doc).with_name("重命名.html")
    original(doc).rename(renamed)
    new_scan = scan_payload(doc)
    new_scan["files"][0]["path"] = renamed.name
    client.post("/internal/v1/scan", json=new_scan, headers=headers)
    renamed_doc = read("kb_list_trash")["items"][0]
    assert renamed_doc["id"] == doc["id"] and renamed_doc["source_path"] == renamed.name
    assert read("kb_list_documents")["items"] == []
    call("kb_restore_document", change(moved))
    assert client.post(
        "/internal/v1/scan", json={**new_scan, "scan_id": str(uuid4())}, headers=headers
    ).json()["stale"]
    assert read("kb_list_documents")["total"] == 1


def test_trash_blocks_same_path_upload_create_and_stale_edit(client, call, read):
    doc = article(call, read)
    original_bytes = original(doc).read_bytes()
    call("kb_trash_document", change(doc))
    for payload in (original_bytes, b"different bytes"):
        result = client.post(
            f"/api/v1/libraries/{doc['library_id']}/upload",
            files={"file": (doc["source_path"], payload)},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 409 and result.json()["error"]["code"] == "document_trashed"
    assert (
        call(
            "kb_create_article",
            {"library_id": doc["library_id"], "title": doc["title"], "body": "<p>overwrite</p>"},
            ok=False,
        ).status_code
        == 409
    )
    assert (
        call(
            "kb_update_article",
            {
                "document_id": doc["id"],
                "expected_hash": doc["content_hash"],
                "title": doc["title"],
                "body": "<p>stale edit</p>",
            },
            ok=False,
        ).status_code
        == 404
    )
    assert original(doc).read_bytes() == original_bytes


def test_permissions_and_purge_requires_trash_and_confirmation(client, call, read, user):
    doc = article(call, read)
    assert call("kb_purge_document", {**change(doc), "confirmed": True}, ok=False).status_code == 409
    outsider = create_user("trash-outsider", "synthetic-outsider-password")
    moved = call("kb_trash_document", change(doc)).json()
    for confirmation in ({}, {"confirmed": False}):
        assert call("kb_purge_document", {**change(moved), **confirmation}, ok=False).status_code == 422
    for action, payload in [
        ("kb_read_trashed_document", {"document_id": doc["id"]}),
        ("kb_trash_document", change(doc)),
        ("kb_restore_document", change(moved)),
        ("kb_purge_document", {**change(moved), "confirmed": True}),
    ]:
        with pytest.raises(Problem) as rejected:
            with transaction() as db:
                invoke(db, Actor(outsider, "user:" + outsider), action, payload, str(uuid4()))
        assert rejected.value.status == 404
        with pytest.raises(Problem) as ai:
            with transaction() as db:
                invoke(
                    db,
                    Actor(user, "client:trash", kind="ai", scopes={"kb:read": ["*"], "kb:write": ["*"]}),
                    action,
                    payload,
                    str(uuid4()),
                )
        assert ai.value.status == 403
    with transaction() as db:
        assert invoke(db, Actor(outsider, "user:" + outsider), "kb_list_trash", {})["items"] == []


def test_purge_removes_only_target_and_blocks_stale_scanner(client, call, read, vectors):
    doc = article(call, read)
    other = article(call, read, title="需要保留的文章")
    path = original(doc)
    archive = path.parent / ".versions" / doc["content_hash"] / "original"
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(path.read_bytes())
    item = call(
        "todo_from_document", {"list_id": read("todo_list_lists")["items"][0]["id"], "document_id": doc["id"]}
    ).json()
    for collection in ("active", "old-model"):
        vectors.upsert(
            collection,
            [
                qm.PointStruct(id=str(uuid4()), vector=[1.0, 0.0], payload={"document_id": row["id"]})
                for row in (doc, other)
            ],
            wait=True,
        )
    moved = call("kb_trash_document", change(doc)).json()
    stale_scan = scan_payload(doc)
    payload = {**change(moved), "confirmed": True}
    result = call("kb_purge_document", payload, key="purge-once")
    assert result.status_code == 200 and result.json()["purge_requested_at"]
    assert not path.exists() and archive.is_file() and original(other).is_file()
    assert read("kb_list_trash")["total"] == 0
    assert call("kb_purge_document", payload, key="purge-once").status_code == 200
    assert read("todo_get_item", {"item_id": item["id"]})["id"] == item["id"]
    assert read("link_list", {"item_id": item["id"]})["items"] == []
    for collection in ("active", "old-model"):
        points, _ = vectors.scroll(collection)
        assert len(points) == 1 and points[0].payload["document_id"] == other["id"]
    with transaction() as db:
        assert db.get(Document, doc["id"]) is None
        assert db.scalar(select(func.count()).select_from(Job).where(Job.document_id == doc["id"])) == 0
        assert db.scalar(
            select(Audit.id).where(Audit.object_id == doc["id"], Audit.action == "kb.document_purged")
        )
    assert client.post("/internal/v1/scan", json=stale_scan, headers=worker_headers()).json()["stale"]
    assert read("kb_list_documents")["total"] == 1


def test_offline_or_changed_original_never_gets_erased(client, call, read, vectors, monkeypatch):
    doc = article(call, read)
    path, raw = original(doc), original(doc).read_bytes()
    moved = call("kb_trash_document", change(doc)).json()
    path.write_bytes(b"externally modified; must keep")
    assert call("kb_restore_document", change(moved), ok=False).status_code == 409
    call("kb_purge_document", {**change(moved), "confirmed": True})
    pending = read("kb_list_trash")["items"][0]
    assert pending["purge_error"] == "source_changed" and path.read_bytes().startswith(b"externally")
    assert (
        call("kb_restore_document", change(pending), ok=False).json()["error"]["code"] == "purge_in_progress"
    )
    path.write_bytes(raw)
    with monkeypatch.context() as patch:
        patch.setattr(settings(), "storage_mode", "nas")
        patch.setattr(settings(), "source_storage_id", str(uuid4()))
        call("kb_purge_document", {**change(pending), "confirmed": True})
        pending = read("kb_list_trash")["items"][0]
        assert pending["purge_error"] == "source_offline" and path.read_bytes() == raw
    call("kb_purge_document", {**change(pending), "confirmed": True})
    assert read("kb_list_trash")["total"] == 0 and not path.exists()


def test_partial_purge_commit_failure_resumes_without_original(client, call, read, vectors, monkeypatch):
    doc = article(call, read)
    moved = call("kb_trash_document", change(doc)).json()
    real_audit = document_trash.audit

    def fail_completion(db, actor, action, *args, **kwargs):
        if action == "kb.document_purged":
            raise RuntimeError("synthetic commit interruption")
        return real_audit(db, actor, action, *args, **kwargs)

    monkeypatch.setattr(document_trash, "audit", fail_completion)
    call("kb_purge_document", {**change(moved), "confirmed": True})
    assert not original(doc).exists() and read("kb_list_trash")["items"][0]["purge_requested_at"]
    monkeypatch.setattr(document_trash, "audit", real_audit)
    assert client.post("/internal/v1/maintenance", json={}, headers=worker_headers()).status_code == 200
    assert read("kb_list_trash")["total"] == 0


def test_index_failure_keeps_source_and_continues_on_retry(client, call, read, vectors, monkeypatch):
    doc = article(call, read)
    moved = call("kb_trash_document", change(doc)).json()
    with monkeypatch.context() as patch:
        patch.setattr(vectors, "delete", lambda *a, **k: (_ for _ in ()).throw(OSError()))
        call("kb_purge_document", {**change(moved), "confirmed": True})
    pending = read("kb_list_trash")["items"][0]
    assert pending["purge_error"] == "cleanup_unavailable" and original(doc).is_file()
    call("kb_purge_document", {**change(pending), "confirmed": True})
    assert read("kb_list_trash")["total"] == 0


def test_worker_lease_fencing_and_grace_period(client, call, read, vectors):
    doc = article(call, read)
    with transaction() as db:
        db.get(Library, doc["library_id"]).online = True
    headers = worker_headers()
    job = client.post("/internal/v1/jobs/claim", json={}, headers=headers).json()["job"]
    assert job["document_id"] == doc["id"]
    moved = call("kb_trash_document", change(doc)).json()
    lease = {"job_id": job["id"], "lease_token": job["lease_token"]}
    for route, data in [("renew", lease), ("fail", {**lease, "code": "parser_timeout"})]:
        assert client.post("/internal/v1/jobs/" + route, json=data, headers=headers).status_code == 409
    call("kb_purge_document", {**change(moved), "confirmed": True})
    assert original(doc).is_file() and read("kb_list_trash")["total"] == 1
    with transaction() as db:
        row = db.get(Document, doc["id"])
        assert row.purge_after_at > now()
        row.purge_after_at = now() - timedelta(seconds=1)
    document_trash.process_purge()
    assert not original(doc).exists() and read("kb_list_trash")["total"] == 0


def test_concurrent_restore_and_purge_only_one_can_win(call, read, user):
    doc = article(call, read)
    moved = call("kb_trash_document", change(doc)).json()

    def execute(name):
        try:
            with transaction() as db:
                invoke(
                    db,
                    Actor(user, "user:" + user),
                    name,
                    {**change(moved), **({"confirmed": True} if name == "kb_purge_document" else {})},
                    str(uuid4()),
                )
            return 200
        except Problem as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(execute, ["kb_restore_document", "kb_purge_document"]))
    assert sorted(outcomes) == [200, 409]
    with transaction() as db:
        row = db.get(Document, doc["id"])
        assert bool(row.trashed_at) == bool(row.purge_requested_at)
        assert row.lifecycle_version == moved["lifecycle_version"] + 1


def test_restore_requires_matching_source_and_marker(call, read):
    doc = article(call, read)
    moved = call("kb_trash_document", change(doc)).json()
    path, raw = original(doc), original(doc).read_bytes()
    path.unlink()
    assert call("kb_restore_document", change(moved), ok=False).json()["error"]["code"] == "original_missing"
    path.write_bytes(raw)
    marker = path.parent / ".kb-source-id"
    marker.write_text(str(uuid4()))
    assert call("kb_restore_document", change(moved), ok=False).status_code == 503
    assert read("kb_list_trash")["total"] == 1


def test_purge_removes_receipt_reference_without_changing_ledger(call, read, vectors):
    doc = article(call, read)
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account", {"book_id": book, "name": "回收站合成账户", "opening_date": "2026-01-01"}
    ).json()["id"]
    entry = call(
        "finance_create_entry",
        {
            "book_id": book,
            "account_id": account,
            "kind": "expense",
            "currency": "CNY",
            "amount": "12.34",
            "business_date": "2026-10-14",
        },
    ).json()
    call(
        "finance_attach_document",
        {"transaction_id": entry["id"], "document_id": doc["id"], "expected_version": entry["version"]},
    )
    before = read("finance_summarize")
    moved = call("kb_trash_document", change(doc)).json()
    assert read("finance_get_transaction", {"transaction_id": entry["id"]})["attachments"] == []
    restored = call("kb_restore_document", change(moved)).json()
    assert len(read("finance_get_transaction", {"transaction_id": entry["id"]})["attachments"]) == 1
    moved = call("kb_trash_document", change(restored)).json()
    call("kb_purge_document", {**change(moved), "confirmed": True})
    assert read("finance_get_transaction", {"transaction_id": entry["id"]})["attachments"] == []
    assert read("finance_summarize") == before


def test_purge_rejects_symlink_and_keeps_external_file(call, read, vectors, tmp_path):
    doc = article(call, read)
    path, raw = original(doc), original(doc).read_bytes()
    moved = call("kb_trash_document", change(doc)).json()
    outside = tmp_path / "external.html"
    outside.write_bytes(raw)
    path.unlink()
    path.symlink_to(outside)
    call("kb_purge_document", {**change(moved), "confirmed": True})
    pending = read("kb_list_trash")["items"][0]
    assert pending["purge_error"] == "invalid_path" and outside.read_bytes() == raw and path.is_symlink()


def batch(docs, **extra):
    return {"documents": [change(doc) for doc in docs], **extra}


def test_batch_trash_restore_across_libraries_is_atomic_and_idempotent(call, read):
    library = call("kb_create_library", {"name": "第二合成资料库"}).json()["id"]
    docs = [article(call, read, title="批量一"), article(call, read, title="批量二", library_id=library)]
    keep = article(call, read, title="不在本批")
    contents = [original(doc).read_bytes() for doc in docs]
    moved = call("kb_trash_documents", batch(docs), key="batch-trash-once").json()
    assert moved["total"] == 2
    assert call("kb_trash_documents", batch(docs), key="batch-trash-once").json() == moved
    assert [doc["id"] for doc in read("kb_list_documents")["items"]] == [keep["id"]]
    assert all(doc["lifecycle_version"] == 2 for doc in moved["items"])
    restored = call("kb_restore_documents", batch(moved["items"]), key="batch-restore-once").json()
    assert call("kb_restore_documents", batch(moved["items"]), key="batch-restore-once").json() == restored
    assert [doc["id"] for doc in restored["items"]] == [doc["id"] for doc in docs]
    assert [original(doc).read_bytes() for doc in docs] == contents
    assert read("kb_list_trash")["total"] == 0
    with transaction() as db:
        assert (
            db.scalar(select(func.count()).select_from(Audit).where(Audit.action == "kb.document_restored"))
            == 2
        )


@pytest.mark.parametrize("action", ["kb_trash_documents", "kb_restore_documents", "kb_purge_documents"])
def test_batch_conflict_rolls_back_prior_items_and_never_starts_cleanup(action, call, read, monkeypatch):
    docs = [article(call, read, title="事务一"), article(call, read, title="事务二")]
    if action != "kb_trash_documents":
        docs = call("kb_trash_documents", batch(docs)).json()["items"]
    states = [(doc["lifecycle_version"], doc["status"]) for doc in docs]
    with transaction() as db:
        generation = db.get(Library, docs[0]["library_id"]).scan_generation
        audit_count = db.scalar(select(func.count()).select_from(Audit))
        job_count = db.scalar(select(func.count()).select_from(Job))
    cleanups = []
    monkeypatch.setattr(document_trash, "process_purge", lambda identifier: cleanups.append(identifier))
    payload = batch(docs, **({"confirmed": True} if action == "kb_purge_documents" else {}))
    payload["documents"][1]["expected_version"] += 1
    response = call(action, payload, ok=False)
    assert response.status_code == 409 and "第 2 份" in response.json()["error"]["message"]
    assert not cleanups
    with transaction() as db:
        rows = [db.get(Document, doc["id"]) for doc in docs]
        assert [(doc.lifecycle_version, doc.status) for doc in rows] == states
        assert not any(doc.purge_requested_at for doc in rows)
        assert db.get(Library, docs[0]["library_id"]).scan_generation == generation
        assert db.scalar(select(func.count()).select_from(Audit)) == audit_count
        assert db.scalar(select(func.count()).select_from(Job)) == job_count


def test_batch_restore_missing_original_keeps_entire_batch_in_trash(call, read):
    docs = [article(call, read, title="恢复一"), article(call, read, title="恢复二")]
    moved = call("kb_trash_documents", batch(docs)).json()["items"]
    original(docs[1]).unlink()
    response = call("kb_restore_documents", batch(moved), ok=False)
    assert response.status_code == 409 and response.json()["error"]["code"] == "original_missing"
    assert read("kb_list_documents")["total"] == 0
    assert all(doc["lifecycle_version"] == 2 for doc in read("kb_list_trash")["items"])
    assert original(docs[0]).is_file()


def test_batch_boundaries_authorization_and_confirmation(call, read, user):
    doc = article(call, read, title="权限边界")
    outsider = create_user("bulk-outsider", "synthetic-bulk-outsider-password")
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == outsider))
        foreign = invoke(
            db,
            Actor(outsider, "user:" + outsider),
            "kb_create_article",
            {"library_id": library.id, "title": "other-private", "body": "<p>synthetic</p>"},
            str(uuid4()),
        )
    response = call("kb_trash_documents", batch([doc, foreign]), ok=False)
    assert response.status_code == 404 and "other-private" not in response.text
    assert read("kb_list_documents")["total"] == 1
    for docs in ([], [change(doc)] * 2, [{**change(doc), "document_id": str(uuid4())} for _ in range(101)]):
        assert call("kb_trash_documents", {"documents": docs}, ok=False).status_code == 422
    for name in ("kb_trash_documents", "kb_restore_documents", "kb_purge_documents"):
        with transaction() as db, pytest.raises(Problem) as error:
            invoke(
                db,
                Actor(user, "ai:bulk", kind="ai", scopes={"kb:write": ["*"]}),
                name,
                batch([doc], **({"confirmed": True} if name == "kb_purge_documents" else {})),
                str(uuid4()),
            )
        assert error.value.code == "forbidden"
    moved = call("kb_trash_documents", batch([doc])).json()["items"]
    for extra in ({}, {"confirmed": False}):
        assert call("kb_purge_documents", batch(moved, **extra), ok=False).status_code == 422
    assert read("kb_list_trash")["total"] == 1 and original(doc).exists()


def test_batch_purge_starts_only_after_all_intents_commit_and_preserves_others(
    call, read, vectors, monkeypatch
):
    docs = [article(call, read, title="删除一"), article(call, read, title="删除二")]
    keep = article(call, read, title="保留文章")
    for name in ("active", "old-model"):
        vectors.upsert(
            name,
            [
                qm.PointStruct(id=str(uuid4()), vector=[1.0, 0.0], payload={"document_id": doc["id"]})
                for doc in [*docs, keep]
            ],
        )
    moved = call("kb_trash_documents", batch(docs)).json()["items"]
    real_process = document_trash.process_purge
    seen = []

    def inspect_commit(identifier):
        if not seen:
            with transaction() as db:
                assert all(db.get(Document, doc["id"]).purge_requested_at for doc in docs)
        seen.append(identifier)
        real_process(identifier)

    monkeypatch.setattr(document_trash, "process_purge", inspect_commit)
    payload = batch(moved, confirmed=True)
    result = call("kb_purge_documents", payload, key="batch-purge-once").json()
    assert result["total"] == 2 and set(seen) == {doc["id"] for doc in docs}
    assert not any(original(doc).exists() for doc in docs) and original(keep).exists()
    assert read("kb_list_trash")["total"] == 0
    for name in ("active", "old-model"):
        points, _ = vectors.scroll(name)
        assert len(points) == 1 and points[0].payload["document_id"] == keep["id"]
    assert call("kb_purge_documents", payload, key="batch-purge-once").json() == result
    assert read("kb_list_documents")["items"][0]["id"] == keep["id"]


def test_overlapping_reverse_order_batches_have_one_winner_without_deadlock(call, read, user):
    from threading import Barrier

    from sqlalchemy import text

    library = call("kb_create_library", {"name": "并发另一库"}).json()["id"]
    docs = [article(call, read, title="并发一"), article(call, read, title="并发二", library_id=library)]
    barrier = Barrier(2)

    def run(items):
        barrier.wait(timeout=5)
        try:
            with transaction() as db:
                db.execute(text("SET LOCAL lock_timeout = '3s'"))
                return invoke(
                    db, Actor(user, "user:" + user), "kb_trash_documents", batch(items), str(uuid4())
                )["total"]
        except Problem as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, order) for order in (docs, list(reversed(docs)))]
        results = [future.result(timeout=10) for future in futures]
    assert sorted(map(str, results)) == ["2", "version_conflict"]
    assert read("kb_list_trash")["total"] == 2
