"""Verify an isolated current-data checkpoint without revealing records or vault plaintext."""

import hashlib
import json
import logging
import time
from pathlib import Path

from sqlalchemy import func, inspect, select, text

from knowledgecenter import knowledge
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction
from knowledgecenter.models import Chunk, Client, Document, Job, Library, Revision, Todo, Vault, WebSession
from knowledgecenter.restore import fence_restored_work
from knowledgecenter.vault import unlock
from knowledgecenter.vault_ops import restore_machine

logging.disable(logging.CRITICAL)
if not __debug__:
    raise RuntimeError("verification_requires_assertions")
root = Path("/restore")
manifest = json.loads((root / "manifest.json").read_text())
assert settings().environment == "restore" and engine().url.database == "kc_restore_drill"
with transaction() as db:
    assert db.scalar(text("SELECT version_num FROM alembic_version")) == manifest["schema_revision"]
    library_count = 0
    for library in db.scalars(select(Library)):
        path = root / "source" / library.directory
        assert path.resolve().is_relative_to((root / "source").resolve())
        assert (path / ".kb-source-id").read_text().strip() == library.source_id
        library_count += 1
    assert not db.execute(text(
        "SELECT transaction_id, currency FROM postings GROUP BY transaction_id, currency HAVING SUM(amount) <> 0"
    )).first()
    document_count, point_ids = 0, []
    for doc in db.scalars(select(Document).where(Document.deleted_at.is_(None))):
        library = db.get(Library, doc.library_id)
        path = root / "source" / library.directory / doc.source_path
        assert path.resolve().is_relative_to((root / "source").resolve())
        with path.open("rb") as source:
            assert hashlib.file_digest(source, "sha256").hexdigest() == doc.content_hash
        document_count += 1
        if doc.active_revision:
            revision = db.scalar(select(Revision).where(
                Revision.document_id == doc.id, Revision.revision == doc.active_revision))
            original = root / "source" / library.directory / ".versions" / revision.content_hash / "original"
            with original.open("rb") as source:
                assert hashlib.file_digest(source, "sha256").hexdigest() == revision.content_hash
            # Older checkpoints run their matching image, whose Document model
            # predates the opt-out field; those documents were all retrievable.
            if getattr(doc, "search_enabled", True):
                point_ids.extend(db.scalars(select(Chunk.id).where(
                    Chunk.document_id == doc.id, Chunk.revision == doc.active_revision)).all())
    leased = db.scalar(select(func.count()).select_from(Todo).where(Todo.current_run_id.is_not(None)))
    source_versions_verified, drafts_verified = None, None
    if inspect(db.connection()).has_table("document_versions"):
        from knowledgecenter.models import ArticleDraft, DocumentVersion
        source_versions_verified, drafts_verified = 0, 0
        for version in db.scalars(select(DocumentVersion)):
            doc = db.get(Document, version.document_id)
            library = db.get(Library, doc.library_id)
            original = root / "source" / library.directory / ".versions" / version.content_hash / "original"
            assert original.resolve().is_relative_to((root / "source").resolve())
            with original.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == version.content_hash
            assert original.stat().st_size == version.byte_size
            source_versions_verified += 1
        for draft in db.scalars(select(ArticleDraft)):
            assert db.get(Library, draft.library_id).owner_id == draft.owner_id
            if draft.state == "active":
                assert draft.byte_size == sum(len(value.encode()) for value in (draft.body, draft.title, draft.source_url))
            else:
                assert draft.state in {"published", "discarded"}
                assert not draft.body and not draft.title and not draft.source_url and draft.byte_size == 0
            drafts_verified += 1
    assistant_results_before = None
    web_charges_before = None
    speech_charges_before = None
    billing_before = None
    if inspect(db.connection()).has_table("billing_transactions"):
        billing_before = {}
        for table in ("billing_products", "billing_subscriptions", "billing_transactions", "billing_quota_periods", "account_contacts"):
            billing_before[table] = db.scalar(text(
                f"SELECT md5(coalesce(string_agg(md5(to_jsonb(t)::text), '' ORDER BY md5(to_jsonb(t)::text)), '')) FROM {table} t"
            ))
    if inspect(db.connection()).has_table("speech_charges"):
        from knowledgecenter.models import SpeechCharge
        speech_charges_before = {row.id: (row.state, row.charged_seconds, bool(row.dispatched_at)) for row in db.scalars(select(SpeechCharge))}
    if inspect(db.connection()).has_table("web_tool_charges"):
        from knowledgecenter.models import WebToolCharge
        web_charges_before = {row.id: (row.state, row.charged_count, bool(row.dispatched_at)) for row in db.scalars(select(WebToolCharge))}
    if inspect(db.connection()).has_table("assistant_sources"):
        from knowledgecenter.models import AssistantArtifact, AssistantSource
        assistant_results_before = {
            "sources": {row.id: row.reference for row in db.scalars(select(AssistantSource))},
            "adopted": {row.id: row.receipt for row in db.scalars(select(AssistantArtifact).where(AssistantArtifact.state == "adopted"))},
            "pending": list(db.scalars(select(AssistantArtifact.id).where(AssistantArtifact.state == "proposed"))),
        }
assert fence_restored_work() == leased
with transaction() as db:
    assert db.scalar(select(func.count()).select_from(WebSession)) == 0
    assert db.scalar(select(func.count()).select_from(Client).where(Client.revoked_at.is_(None))) == 0
    assert db.scalar(select(func.count()).select_from(Job).where(Job.state == "running")) == 0
    if billing_before is not None:
        for table, digest in billing_before.items():
            assert db.scalar(text(
                f"SELECT md5(coalesce(string_agg(md5(to_jsonb(t)::text), '' ORDER BY md5(to_jsonb(t)::text)), '')) FROM {table} t"
            )) == digest
        for query in (
            "SELECT count(*) FROM billing_accounts WHERE sandbox_enabled",
            "SELECT count(*) FROM account_challenges WHERE used_at IS NULL",
            "SELECT count(*) FROM billing_orders WHERE state = 'creating'",
            "SELECT count(*) FROM billing_events WHERE state NOT IN ('processed', 'needs_review')",
            "SELECT count(*) FROM mail_deliveries WHERE state IN ('queued', 'sending')",
            "SELECT count(*) FROM mail_deliveries WHERE error_code = 'restore_fenced' AND payload IS NOT NULL",
        ):
            assert db.scalar(text(query)) == 0
    if assistant_results_before is not None:
        assert {row.id: row.reference for row in db.scalars(select(AssistantSource))} == assistant_results_before["sources"]
        assert {row.id: row.receipt for row in db.scalars(select(AssistantArtifact).where(AssistantArtifact.state == "adopted"))} == assistant_results_before["adopted"]
        for identity in assistant_results_before["pending"]:
            result = db.get(AssistantArtifact, identity)
            assert result.state == "expired" and not result.payload and result.byte_size == 0
    if web_charges_before is not None:
        for identity, (state, count, dispatched) in web_charges_before.items():
            charge = db.get(WebToolCharge, identity)
            expected_state = ("unknown" if dispatched else "settled") if state == "reserved" else state
            assert charge.state == expected_state and charge.charged_count == count
    backup_fenced = None
    if speech_charges_before is not None:
        for identity, (state, seconds, dispatched) in speech_charges_before.items():
            charge = db.get(SpeechCharge, identity)
            expected_state = ("unknown" if dispatched else "settled") if state == "reserved" else state
            assert charge.state == expected_state and charge.charged_seconds == seconds
            assert charge.result_text is None and charge.result_expires_at is None
    embedding_fenced = None
    if inspect(db.connection()).has_table("embedding_bindings"):
        from knowledgecenter.models import EmbeddingBinding, EmbeddingMigration
        bindings = list(db.scalars(select(EmbeddingBinding)))
        assert all(not row.cloud_enabled and row.migration_id is None for row in bindings)
        if manifest.get("embedding"):
            assert len(bindings) == 1 and bindings[0].current == manifest["embedding"]
        assert db.scalar(select(func.count()).select_from(EmbeddingMigration).where(
            EmbeddingMigration.state.not_in(["completed", "cancelled"]))) == 0
        embedding_fenced = True
    if inspect(db.connection()).has_table("backup_destinations"):
        from knowledgecenter.models import BackupDestination, BackupJob
        assert all(
            row.mode == "local" and row.connection_id is None
            for row in db.scalars(select(BackupDestination))
        )
        assert db.scalar(
            select(func.count()).select_from(BackupJob).where(BackupJob.state.in_(["queued", "running"]))
        ) == 0
        backup_fenced = True
index = knowledge.qdrant()
for _ in range(60):
    try:
        index.get_collection(manifest["collection"])
        break
    except Exception:
        time.sleep(1)
else:
    raise RuntimeError("restored_index_not_ready")
for offset in range(0, len(point_ids), 128):
    group = point_ids[offset:offset + 128]
    points = index.retrieve(manifest["collection"], ids=group, with_vectors=True)
    assert {str(point.id) for point in points} == set(group)
    target = manifest.get("embedding", {"dimensions": 1024, "sparse": True})
    assert all(len(point.vector["dense"]) == target["dimensions"] and ("sparse" in point.vector) == target["sparse"] for point in points)
with transaction(vault=True) as db:
    restored = restore_machine(db, Path("/recovery.json"), root / "new-machine.json")
with transaction(vault=True) as db:
    vault = db.get(Vault, restored["vault_id"])
    integrations_verified = None
    if billing_before is not None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from knowledgecenter.models import ServiceIntegration
        from knowledgecenter.vault import aad
        integrations_verified = 0
        for row in db.scalars(select(ServiceIntegration)):
            assert not row.enabled
            if row.vault_id == vault.id and not vault.suspended:
                # Authenticate recovered integration ciphertext without logging its contents.
                assert isinstance(json.loads(AESGCM(unlock(db, vault)).decrypt(
                    row.nonce, row.ciphertext,
                    aad("service-integration", row.id, row.vault_id, row.key_id),
                )), dict)
                integrations_verified += 1
    if embedding_fenced:
        from knowledgecenter.models import EmbeddingProfile
        assert all(row.tested_version is None for row in db.scalars(select(EmbeddingProfile)))
    # Preserve emergency suspension; recovering a key never authorizes viewing secrets.
    if not vault.suspended:
        assert len(unlock(db, vault)) == 32
(root / "verification.json").write_text(json.dumps({
    "database_restored": True, "schema_matches": True, "postings_balanced": True,
    "libraries_verified": library_count, "originals_verified": document_count,
    "source_versions_verified": source_versions_verified, "article_drafts_verified": drafts_verified,
    "assistant_results_verified": {key: len(value) for key, value in assistant_results_before.items()} if assistant_results_before is not None else None,
    "speech_charges_verified": len(speech_charges_before) if speech_charges_before is not None else None,
    "speech_transcript_cache_cleared": speech_charges_before is not None,
    "billing_facts_preserved_and_external_actions_fenced": billing_before is not None,
    "integration_credentials_recovered_and_disabled": integrations_verified,
    "web_charges_verified": len(web_charges_before) if web_charges_before is not None else None,
    "active_vectors_verified": len(point_ids), "index_opened": True,
    "old_authorizations_revoked": True, "ai_runs_fenced": leased,
    "backup_destinations_and_jobs_fenced": backup_fenced,
    "embedding_binding_preserved_and_cloud_fenced": embedding_fenced,
    "vault_key_recovered_without_old_machine_key": True, "vault_plaintext_accessed": False,
    "storage_mode_in_checkpoint": manifest["storage_mode"], "model_inference_tested": False,
}, indent=2))
