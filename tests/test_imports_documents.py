import hashlib
import io
from uuid import uuid4

from openpyxl import Workbook

from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.embedding import chunk_id
from knowledgecenter.knowledge import CHUNK_VERSION, PARSER_VERSION
from knowledgecenter.models import Library


def worker(client):
    path = settings().worker_token_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("synthetic-worker-only-token")
    return {"Authorization": "Bearer synthetic-worker-only-token"}


def test_upload_scan_revision_and_offline_never_delete(client, call, read, user):
    library = read("kb_list_libraries")["items"][0]["id"]
    filename = str(uuid4()) + ".txt"
    text = "松树试验文档：恢复演练使用独立目录，验证账本与凭据。"
    key = str(uuid4())
    response = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": (filename, text.encode())},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 200, response.text
    doc = response.json()
    replay = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": (filename, text.encode())},
        headers={"Idempotency-Key": key},
    )
    assert replay.json()["id"] == doc["id"]
    assert client.get("/api/v1/documents/" + doc["id"] + "/original").content == text.encode()
    headers = worker(client)
    with transaction() as db:
        lib = db.get(Library, library)
        source_id = lib.source_id
        generation = lib.scan_generation
    scan = {
        "scan_id": str(uuid4()),
        "library_id": library,
        "source_id": source_id,
        "scan_generation": generation,
        "healthy": True,
        "files": [
            {
                "path": filename,
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "size": len(text.encode()),
            }
        ],
    }
    assert client.post("/internal/v1/scan", json=scan, headers=headers).status_code == 200
    assert client.post("/internal/v1/scan", json=scan, headers=headers).json()["replayed"]
    job = client.post("/internal/v1/jobs/claim", json={}, headers=headers).json()["job"]
    checksum = hashlib.sha256(text.encode()).hexdigest()
    revision = hashlib.sha256(
        (checksum + PARSER_VERSION + CHUNK_VERSION + settings().embedding_revision).encode()
    ).hexdigest()
    published = client.post(
        "/internal/v1/jobs/publish",
        headers=headers,
        json={
            "job_id": job["id"],
            "lease_token": job["lease_token"],
            "content_hash": checksum,
            "revision": revision,
            "model_revision": settings().embedding_revision,
            "chunks": [{"id": chunk_id(doc["id"], revision, 0), "text": text, "location": {"line_start": 1}}],
        },
    )
    assert published.status_code == 200, published.text
    evidence = read("kb_read_document", {"document_id": doc["id"]})
    assert evidence["items"][0]["text"] == text
    replacement = "松树试验文档：修订后的恢复说明。"
    response = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": (filename, replacement.encode())},
        data={"replace_document_id": doc["id"], "expected_hash": checksum},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 200, response.text
    # Reading the published revision must never return the newly uploaded bytes.
    assert (
        client.get("/api/v1/documents/" + doc["id"] + "/original", params={"revision": revision}).content
        == text.encode()
    )
    stale = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": (filename, b"stale overwrite")},
        data={"replace_document_id": doc["id"], "expected_hash": checksum},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert stale.status_code == 409
    with transaction() as db:
        scan["scan_generation"] = db.get(Library, library).scan_generation
    for _ in range(5):
        client.post(
            "/internal/v1/scan",
            headers=headers,
            json={**scan, "scan_id": str(uuid4()), "healthy": False, "files": []},
        )
    assert read("kb_read_chunk", {"chunk_id": evidence["items"][0]["chunk_id"], "revision": revision})[
        "items"
    ]
    for _ in range(3):
        client.post("/internal/v1/scan", headers=headers, json={**scan, "scan_id": str(uuid4()), "files": []})
    assert client.get("/api/v1/documents/" + doc["id"] + "/original").status_code == 404


def test_document_boundary_and_sensitive_content(client, call, read, tmp_path):
    import pytest

    from knowledgecenter.common import Problem
    from knowledgecenter.parsers import parse

    library = read("kb_list_libraries")["items"][0]["id"]
    for filename in ["../escape.txt", ".env", "servers.json", "page.svg"]:
        result = client.post(
            f"/api/v1/libraries/{library}/upload",
            files={"file": (filename, b"no secrets")},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 400
    doc = tmp_path / "private.txt"
    doc.write_text("password = synthetic-super-secret-value")
    with pytest.raises(Problem) as error:
        parse(doc)
    assert error.value.code == "quarantined_sensitive"
    html = tmp_path / "safe.html"
    html.write_text('<p>可读内容</p><script>attack()</script><iframe src="https://example.org"></iframe>')
    assert all("attack" not in part["text"] for part in parse(html))


def test_offline_library_does_not_starve_online_queue(client, call, read):
    one = read("kb_list_libraries")["items"][0]["id"]
    two = call("kb_create_library", {"name": "在线资料"}).json()["id"]
    for lib in [one, two]:
        result = client.post(
            f"/api/v1/libraries/{lib}/upload",
            files={"file": (str(uuid4()) + ".txt", b"safe content")},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 200
    with transaction() as db:
        db.get(Library, two).online = True
    result = client.post("/internal/v1/jobs/claim", json={}, headers=worker(client))
    assert result.json()["job"]["library_id"] == two


def test_import_preview_corrections_and_source_dedup(client, call, read):
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account", {"book_id": book, "name": "导入账户", "opening_date": "2026-01-01"}
    ).json()["id"]
    base = {
        "book_id": book,
        "business_date": "2026-10-11",
        "account_id": account,
        "currency": "CNY",
        "amount": "25.10",
        "kind": "expense",
        "merchant": "咖啡",
        "category": "餐饮",
    }
    request = {
        "book_id": book,
        "source_name": "银行",
        "filename": "test.csv",
        "file_hash": "a" * 64,
        "rows": [
            {"source_id": "one", "entry": base},
            {"source_id": "two", "entry": {**base, "amount": "invalid"}},
        ],
    }
    preview = call("finance_preview_import", request).json()
    assert [x["status"] for x in preview["rows"]] == ["ready", "error"]
    result = call(
        "finance_commit_import",
        {
            "batch_id": preview["batch_id"],
            "rows": [
                {"index": 0, "entry": base},
                {"index": 1, "entry": base, "confirm_possible_duplicate": True},
            ],
        },
    ).json()
    assert result["created"] == 2
    again = call("finance_preview_import", request).json()
    assert again["rows"][0]["status"] == "duplicate"
    other = call(
        "finance_preview_import",
        {**request, "source_name": "另一来源", "rows": [{"source_id": "one", "entry": base}]},
    ).json()
    assert other["rows"][0]["status"] == "review"
    assert (
        call(
            "finance_commit_import",
            {"batch_id": other["batch_id"], "rows": [{"index": 0, "entry": base}]},
            ok=False,
        ).status_code
        == 409
    )
    assert read("finance_summarize")["totals"][0]["expense"] == "50.20"
    exported = client.get("/api/v1/finance/export")
    assert exported.status_code == 200 and exported.text.count("25.10") == 2
    workbook = Workbook()
    workbook.active.append(["日期", "金额"])
    workbook.active.append(["2026-10-11", "30.20"])
    stream = io.BytesIO()
    workbook.save(stream)
    result = client.post("/api/v1/finance/import/read", files={"file": ("import.xlsx", stream.getvalue())})
    assert result.status_code == 200 and result.json()["headers"] == ["日期", "金额"]


def test_unique_rename_preserves_document_and_duplicate_keeps_identity(client, call, read):
    library = read("kb_list_libraries")["items"][0]["id"]
    payload = b"Rename identity evidence"
    result = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": ("before.txt", payload)},
        headers={"Idempotency-Key": str(uuid4())},
    )
    original_id = result.json()["id"]
    with transaction() as db:
        lib = db.get(Library, library)
        source_id, generation = lib.source_id, lib.scan_generation
    item = {"path": "after.txt", "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
    response = client.post(
        "/internal/v1/scan",
        headers=worker(client),
        json={
            "scan_id": str(uuid4()),
            "library_id": library,
            "source_id": source_id,
            "scan_generation": generation,
            "healthy": True,
            "files": [item],
        },
    )
    assert response.status_code == 200
    documents = read("kb_list_documents", {"library_id": library})["items"]
    assert (
        len(documents) == 1
        and documents[0]["id"] == original_id
        and documents[0]["source_path"] == "after.txt"
    )
    with transaction() as db:
        generation = db.get(Library, library).scan_generation
    client.post(
        "/internal/v1/scan",
        headers=worker(client),
        json={
            "scan_id": str(uuid4()),
            "library_id": library,
            "source_id": source_id,
            "scan_generation": generation,
            "healthy": True,
            "files": [item, {**item, "path": "duplicate.txt"}],
        },
    )
    documents = read("kb_list_documents", {"library_id": library})["items"]
    assert len(documents) == 2 and len({doc["id"] for doc in documents}) == 2


def test_document_to_todo_is_atomic_and_receipts_recheck_permissions(client, call, read, user):
    import pytest

    from knowledgecenter.actions import invoke
    from knowledgecenter.common import Actor

    library = read("kb_list_libraries")["items"][0]["id"]
    document = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": ("receipt.txt", b"Synthetic receipt")},
        headers={"Idempotency-Key": str(uuid4())},
    ).json()
    list_id = read("todo_list_lists")["items"][0]["id"]
    assert (
        call(
            "todo_from_document", {"document_id": document["id"], "list_id": "missing"}, ok=False
        ).status_code
        == 404
    )
    assert read("todo_list_items")["total"] == 0
    payload = {"document_id": document["id"], "list_id": list_id}
    item = call("todo_from_document", payload, key="document-to-todo").json()
    assert call("todo_from_document", payload, key="document-to-todo").json()["id"] == item["id"]
    assert len(read("link_list", {"item_id": item["id"]})["items"]) == 1
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account", {"book_id": book, "name": "票据账户", "opening_date": "2026-10-01"}
    ).json()["id"]
    entry = call(
        "finance_create_entry",
        {
            "book_id": book,
            "account_id": account,
            "kind": "expense",
            "business_date": "2026-10-11",
            "currency": "CNY",
            "amount": "10.00",
        },
    ).json()
    call(
        "finance_attach_document",
        {"transaction_id": entry["id"], "document_id": document["id"], "expected_version": 1},
    )
    references = read("link_references", {"target_type": "document", "target_id": document["id"]})
    assert {(row["page"], row["id"]) for row in references["items"]} == {
        ("todos", item["id"]),
        ("finance", entry["id"]),
    }
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Problem

    outsider = create_user("other-reader", "synthetic-other-password")
    with pytest.raises(Problem) as denied:
        with transaction() as db:
            invoke(
                db,
                Actor(outsider, "user:" + outsider),
                "link_references",
                {"target_type": "document", "target_id": document["id"]},
            )
    assert denied.value.status == 404
    actor = Actor(user, "client:receipt-test", kind="ai", scopes={"finance:read": [book]})
    with transaction() as db:
        detail = invoke(db, actor, "finance_get_transaction", {"transaction_id": entry["id"]})
        assert detail["attachments"] == []
    actor.scopes["kb:read"] = [library]
    with transaction() as db:
        detail = invoke(db, actor, "finance_get_transaction", {"transaction_id": entry["id"]})
        assert len(detail["attachments"]) == 1
    assert read("finance_summarize")["totals"][0]["expense"] == "10.00"
