"""Document organization and retrieval opt-out against isolated PostgreSQL and Worker."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_embedding import create_profile, decision, seed, snapshot, start
from test_embedding import runtime as embedding_runtime

from knowledgecenter import embedding_provider, worker
from knowledgecenter.actions import invoke
from knowledgecenter.assistant_document_context import redact_current, references
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Chunk, Document, EmbeddingBinding, Job, Library

runtime = embedding_runtime


def test_revoked_document_evidence_is_omitted_from_model_history(call, read, user, client):
    from test_assistant import connection
    model = connection(client)
    from knowledgecenter.assistant_runtime import model_history
    from knowledgecenter.models import AssistantConversation, AssistantRun, AssistantToolCall, WebSession, now

    doc = article(call, read)
    with transaction() as db:
        conversation = AssistantConversation(owner_id=user)
        db.add(conversation)
        db.flush()
        session = db.scalar(select(WebSession.id).where(WebSession.user_id == user))
        common = dict(owner_id=user, conversation_id=conversation.id, request_hash="synthetic", connection_id=model["id"], connection_version=1, model={"model": "synthetic", "protocol": "chat_completions"}, modules=["knowledge"], session_hash=session)
        old = AssistantRun(**common, request_key="old-evidence", prompt="read", state="completed", created_at=now() - timedelta(minutes=1), context=[{"role": "user", "content": "old prompt"}, {"role": "assistant", "content": "SYNTHETIC_PRIVATE_BODY"}])
        current = AssistantRun(**common, request_key="current-evidence", prompt="continue", state="running", context=[{"role": "user", "content": "continue"}])
        db.add_all([old, current])
        db.flush()
        db.add(AssistantToolCall(run_id=old.id, ordinal=1, provider_id="read-doc", name="kb_read_document", schema_hash="synthetic", arguments={"document_id": doc["id"]}, fingerprint="synthetic", state="completed", result={"id": doc["id"], "source_path": doc["source_path"], "items": [{"text": "SYNTHETIC_PRIVATE_BODY"}]}))
        run_id = current.id
    assert "SYNTHETIC_PRIVATE_BODY" in json.dumps(model_history(run_id)[0])
    update(call, doc, search_enabled=False)
    history = model_history(run_id)[0]
    assert history == [{"role": "user", "content": "continue"}]
    with transaction() as db:
        # Human conversation history remains intact, even though it is not resent.
        old = db.scalar(select(AssistantRun).where(AssistantRun.request_key == "old-evidence"))
        assert "SYNTHETIC_PRIVATE_BODY" in json.dumps(old.context)
        db.get(AssistantRun, run_id).state = "completed"


def version(doc):
    return {"document_id": doc["id"], "expected_version": doc["lifecycle_version"], "expected_hash": doc["content_hash"]}


def article(call, read, title="Workspace page", **extra):
    return call("kb_create_article", {"library_id": read("kb_list_libraries")["items"][0]["id"], "title": title, "body": "<h2>Notes</h2><p>Synthetic page.</p>", **extra}).json()


def update(call, doc, **extra):
    return call("kb_update_document", {**version(doc), **extra}).json()


def test_workspace_hierarchy_favorites_labels_and_conflicts(call, read):
    parent = article(call, read, "Project handbook")
    child = article(call, read, "Meeting notes", parent_id=parent["id"])
    changed = update(call, child, labels=[" Project ", "Decisions", "Project"], favorite=True, title="Team decisions")
    assert changed["labels"] == ["Project", "Decisions"]
    assert changed["parent_id"] == parent["id"] and changed["favorite"]
    assert read("kb_list_documents", {"favorite": True})["total"] == 1
    assert read("kb_list_documents", {"label": "Decisions"})["items"][0]["title"] == "Team decisions"
    assert read("kb_read_article", {"document_id": child["id"]})["title"] == "Team decisions"
    children = read("kb_list_document_children", {"library_id": parent["library_id"]})
    assert children["total"] == 1 and children["items"][0]["children_count"] == 1
    nav = read("kb_document_navigation", {"document_id": child["id"]})
    assert nav["document"]["id"] == child["id"] and nav["document"]["source_path"]
    assert nav["ancestors"][0]["id"] == parent["id"]
    summary = read("kb_workspace_summary", {"library_id": parent["library_id"]})
    assert summary == {"total": 2, "favorites": 1, "searchable": 2, "trash": 0, "labels": ["Decisions", "Project"]}
    assert call("kb_update_document", {**version(child), "favorite": False}, ok=False).status_code == 409
    assert call("kb_update_document", {**version(parent), "parent_id": child["id"]}, ok=False).json()["error"]["code"] == "hierarchy_cycle"
    assert call("kb_update_article", {"document_id": changed["id"], "expected_hash": changed["content_hash"], "expected_version": child["lifecycle_version"], "title": "stale", "body": "<p>stale</p>"}, ok=False).status_code == 409


def test_tree_retains_children_when_parent_trashed_and_rejoins_on_restore(call, read):
    parent = article(call, read, "Parent")
    child = article(call, read, "Child", parent_id=parent["id"])
    trashed = call("kb_trash_document", version(parent)).json()
    roots = read("kb_list_document_children", {"library_id": parent["library_id"]})
    assert roots["items"][0]["id"] == child["id"]
    call("kb_restore_document", version(trashed))
    assert read("kb_document_navigation", {"document_id": child["id"]})["ancestors"][0]["id"] == parent["id"]


def test_long_page_title_remains_editable_after_metadata_rename(call, read):
    doc = article(call, read, "Short title")
    title = "长标题" * 100
    renamed = update(call, doc, title=title)
    edited = call("kb_update_article", {**version(renamed), "title": title, "body": "<p>Edited after rename.</p>"}).json()
    current = read("kb_read_article", {"document_id": doc["id"]})
    assert edited["title"] == current["title"] == title
    assert "Edited after rename." in current["body"]
    assert call("kb_update_article", {**version(edited), "title": title + "x", "body": "<p>Too long</p>"}, ok=False).status_code == 422


def test_workspace_parent_permission_and_library_boundary(call, read, user):
    first = article(call, read)
    other = call("kb_create_library", {"name": "Other space", "description": "A distinct space"}).json()
    assert call("kb_create_article", {"library_id": other["id"], "title": "bad", "body": "<p>bad</p>", "parent_id": first["id"]}, ok=False).status_code == 409
    with transaction() as db:
        foreign = Actor(str(uuid4()), "foreign")
        with pytest.raises(Problem, match="资料库不存在"):
            invoke(db, foreign, "kb_list_document_children", {"library_id": first["library_id"]})
    with transaction() as db:
        bot = Actor(user, "bot", kind="assistant", scopes={"kb:write": ["*"]}, delegated_action="kb_update_document")
        with pytest.raises(Problem, match="本人"):
            invoke(db, bot, "kb_update_document", {**version(first), "search_enabled": False}, "bot-policy")


def test_opt_out_filters_vector_fallback_and_machine_id_reads(client, call, read, user, runtime, monkeypatch):
    seed(client, runtime)
    doc = read("kb_list_documents")["items"][0]
    assert read("kb_search", {"query": "gardens"})["items"]
    disabled = update(call, doc, search_enabled=False)
    assert not disabled["search_enabled"]
    assert read("kb_search", {"query": "gardens"})["items"] == []
    def unavailable(*args, **kwargs):
        raise OSError("synthetic offline")
    monkeypatch.setattr(embedding_provider, "embed", unavailable)
    assert read("kb_search", {"query": "gardens"})["items"] == []
    # Human browsing, title lookup, originals and saved revisions remain available.
    assert read("kb_list_documents", {"query": "example"})["total"] == 1
    assert read("kb_read_document", {"document_id": doc["id"]})["items"]
    assert client.get(f"/api/v1/documents/{doc['id']}/original").status_code == 200
    with transaction() as db:
        chunk = db.scalar(select(Chunk).where(Chunk.document_id == doc["id"]))
        for name, payload in [("kb_read_document", {"document_id": doc["id"]}), ("kb_read_chunk", {"chunk_id": chunk.id, "revision": chunk.revision})]:
            actor = Actor(user, "external-ai", kind="ai", scopes={"kb:read": [doc["library_id"]]})
            with pytest.raises(Problem):
                invoke(db, actor, name, payload)
        assistant = Actor(user, "builtin", kind="assistant", scopes={"kb:read": ["*"]}, delegated_action="kb_list_documents")
        assert invoke(db, assistant, "kb_list_documents", {})["total"] == 0
    trashed = call("kb_trash_document", version(disabled)).json()
    with transaction() as db:
        assistant.delegated_action = "kb_read_trashed_document"
        with pytest.raises(Problem):
            invoke(db, assistant, "kb_read_trashed_document", {"document_id": doc["id"]})
    restored = call("kb_restore_document", version(trashed)).json()
    assert not restored["search_enabled"]


def test_reading_only_worker_never_calls_models_or_qdrant(client, call, read, runtime, monkeypatch):
    doc = article(call, read, search_enabled=False)
    _, sent, headers, work = runtime
    with transaction() as db:
        db.get(Library, doc["library_id"]).online = True
        binding = db.get(EmbeddingBinding, "knowledge")
        binding.cloud_enabled = False
        binding.current = {**binding.current, "profile_id": "paused-cloud"}
    job = work("jobs/claim", {})["job"]
    assert job["embedding"]["index_enabled"] is False
    denied = client.post("/internal/v1/jobs/embed", headers=headers, json={"job_id": job["id"], "lease_token": job["lease_token"], "items": [{"text": "never send"}]})
    assert denied.status_code == 409
    worker.process(job, None)
    assert not sent
    assert read("kb_read_document", {"document_id": doc["id"]})["items"]
    with transaction() as db:
        assert db.get(Job, job["id"]).state == "done"


def test_opt_out_fences_claimed_job_and_reenable_rebuilds(client, call, read, runtime):
    doc = article(call, read)
    index, sent, headers, work = runtime
    with transaction() as db:
        db.get(Library, doc["library_id"]).online = True
    stale = work("jobs/claim", {})["job"]
    disabled = update(call, doc, search_enabled=False)
    lease = {"job_id": stale["id"], "lease_token": stale["lease_token"]}
    assert client.post("/internal/v1/jobs/embed", headers=headers, json={**lease, "items": [{"text": "stale"}]}).status_code == 409
    reading = work("jobs/claim", {})["job"]
    worker.process(reading, index)
    assert not sent
    enabled = update(call, disabled, search_enabled=True)
    assert enabled["status"] == "queued"
    indexing = work("jobs/claim", {})["job"]
    worker.process(indexing, index)
    assert sent and read("kb_search", {"query": "Synthetic"})["items"]


def test_bulk_policy_is_atomic_idempotent_and_survives_scans(call, read):
    first, second = article(call, read, "One"), article(call, read, "Two")
    bad = {**version(second), "expected_version": 99}
    assert call("kb_update_documents", {"documents": [version(first), bad], "search_enabled": False}, ok=False).status_code == 409
    assert all(d["search_enabled"] for d in read("kb_list_documents")["items"])
    payload = {"documents": [version(first), version(second)], "search_enabled": False}
    changed = call("kb_update_documents", payload, key="batch-policy").json()
    assert call("kb_update_documents", payload, key="batch-policy").json() == changed
    from knowledgecenter.knowledge import ingest_path
    with transaction() as db:
        row = db.get(Document, first["id"])
        library = db.get(Library, first["library_id"])
        ingest_path(db, library, row.source_path, "a" * 64, 42)
        assert row.search_enabled is False
    assert read("kb_list_documents", {"search_enabled": False})["total"] == 2


def test_migration_excludes_reading_only_documents(client, call, read, runtime):
    seed(client, runtime)
    article(call, read, "Local reading", search_enabled=False)
    profile = create_profile(client)
    migration = start(client, profile["id"])
    assert migration["total"] == 1
    index, _, _, work = runtime
    worker.process(work("jobs/claim", {})["job"], index)
    ready = snapshot(client)["migrations"][0]
    assert ready["state"] == "ready"
    decision(client, ready, "switch")
    reading = work("jobs/claim", {})["job"]
    assert reading["embedding"]["index_enabled"] is False
    worker.process(reading, None)
    assert read("kb_list_documents", {"search_enabled": False})["items"][0]["status"] == "ready"


def test_context_redaction_preserves_tool_protocol_and_explicit_user_prompt():
    doc = str(uuid4())
    assert references({"items": [{"document_id": doc}]}) == {doc}
    assert references({"truncated": True, "preview": '{"document_id": "' + doc + '"'}) == {doc}
    messages = [{"role": "user", "content": "Read my notes"}, {"role": "assistant", "tool_calls": [{"id": "call"}]}, {"role": "tool", "tool_call_id": "call", "content": "old document text"}, {"role": "assistant", "content": "A paraphrase of old document text"}]
    safe = redact_current(messages, {"call"})
    assert len(safe) == 3 and safe[0] == messages[0] and safe[1] == messages[1]
    assert json.loads(safe[-1]["content"])["unavailable"] and "old document" not in str(safe)
