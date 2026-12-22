"""Container-only acceptance checks. Never print data, credential values or private keys."""

import hashlib
import json
import logging
import time
from pathlib import Path

from sqlalchemy import func, select, text

from knowledgecenter import knowledge, ledger, todos, vault  # noqa: F401 -- register shared actions
from knowledgecenter.actions import invoke
from knowledgecenter.common import Actor
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction
from knowledgecenter.models import (
    Book,
    Chunk,
    Client,
    Document,
    Job,
    Library,
    Revision,
    Todo,
    TodoRun,
    WebSession,
)
from knowledgecenter.restore import fence_restored_work
from knowledgecenter.vault_ops import restore_machine

logging.disable(logging.CRITICAL)
root = Path("/restore")
state = json.loads((root / "acceptance-state.json").read_text())
manifest = json.loads((root / "manifest.json").read_text())
assert settings().environment == "restore" and engine().url.database == "kc_restore_drill"
actor = Actor(state["owner_id"], "user:" + state["owner_id"])
with transaction() as db:
    assert db.scalar(text("SELECT version_num FROM alembic_version")) == manifest["schema_revision"]
    assert db.get(Book, state["book_id"]).name == state["label"]
    assert db.get(Library, state["library_id"]).name == state["label"]
    leased = {
        row.id: (row.generation, row.current_run_id)
        for row in db.scalars(select(Todo).where(Todo.current_run_id.is_not(None)))
    }
    assert state["running_todo_id"] in leased
    assert leased[state["running_todo_id"]][1] == state["run"]["run_id"]
assert fence_restored_work() == len(leased)
with transaction() as db:
    assert db.scalar(select(func.count()).select_from(WebSession)) == 0
    assert db.scalar(select(func.count()).select_from(Client).where(Client.revoked_at.is_(None))) == 0
    for item_id, (generation, run_id) in leased.items():
        item = db.get(Todo, item_id)
        assert item.generation > generation and item.status == "blocked" and item.current_run_id == run_id
        assert db.get(TodoRun, run_id).state == "restore_needs_review"
    assert db.scalar(select(func.count()).select_from(Job).where(Job.state == "running")) == 0
    balances = {
        row["name"]: row["balance"]
        for row in invoke(db, actor, "finance_list_accounts", {})["items"]
        if row["book_id"] == state["book_id"]
    }
    assert balances == state["balances"]
    assert not db.execute(
        text(
            "SELECT transaction_id, currency FROM postings GROUP BY transaction_id, currency HAVING SUM(amount) <> 0"
        )
    ).first()
    documents = db.scalars(
        select(Document).where(Document.deleted_at.is_(None), Document.active_revision.is_not(None))
    ).all()
    assert set(state["documents"].values()) <= {row.id for row in documents}
    points_expected, originals = {}, 0
    for doc in documents:
        revision = db.scalar(
            select(Revision).where(Revision.document_id == doc.id, Revision.revision == doc.active_revision)
        )
        assert revision and revision.content_hash and revision.model_revision == manifest["model_revision"]
        library = db.get(Library, doc.library_id)
        original = root / "source" / library.directory / ".versions" / revision.content_hash / "original"
        assert original.resolve().is_relative_to((root / "source").resolve())
        with original.open("rb") as source:
            assert hashlib.file_digest(source, "sha256").hexdigest() == revision.content_hash
        chunks = db.scalars(
            select(Chunk).where(Chunk.document_id == doc.id, Chunk.revision == doc.active_revision)
        ).all()
        assert len(chunks) == revision.chunk_count and chunks
        for chunk in chunks:
            points_expected[chunk.id] = {
                "document_id": doc.id,
                "library_id": doc.library_id,
                "revision": doc.active_revision,
            }
        originals += 1
client = knowledge.qdrant()
for _ in range(60):
    try:
        client.get_collection(manifest["collection"])
        break
    except Exception:
        time.sleep(1)
else:
    raise RuntimeError("restored_index_not_ready")
ids = list(points_expected)
for offset in range(0, len(ids), 128):
    group = ids[offset : offset + 128]
    points = client.retrieve(manifest["collection"], ids=group, with_payload=True, with_vectors=True)
    assert {str(point.id) for point in points} == set(group)
    for point in points:
        assert all(point.payload.get(key) == value for key, value in points_expected[str(point.id)].items())
        assert len(point.vector["dense"]) == 1024 and "sparse" in point.vector
with transaction(vault=True) as db:
    restore_machine(db, Path("/recovery.json"), root / "new-machine.json")
with transaction(vault=True) as db:
    secret = invoke(db, actor, "secrets_view", {"secret_id": state["secret_id"]})
    assert secret["password"] == "SYNTHETIC_ONLY_NO_ACCOUNT_20261012"
(root / "verification.json").write_text(
    json.dumps(
        {
            "database_restored": True,
            "balances_match": True,
            "postings_balanced": True,
            "originals_verified": originals,
            "active_vectors_verified": len(ids),
            "old_authorizations_revoked": True,
            "ai_runs_fenced": len(leased),
            "vault_recovered_without_old_machine_key": True,
            "model_inference_tested": False,
        },
        indent=2,
    )
)
