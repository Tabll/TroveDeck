"""Real database provenance, scope boundaries and human-only adoption receipts."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_assistant import begin, connection

from knowledgecenter import assistant_artifacts as artifacts
from knowledgecenter import assistant_context as context
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.actions import invoke
from knowledgecenter.assistant_scope import SourceScope
from knowledgecenter.assistant_sources import capture, for_run, read_source
from knowledgecenter.assistant_tools import delegated_actor, internal_tools
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    ArticleDraft,
    AssistantArtifact,
    AssistantConversation,
    AssistantRun,
    AssistantSource,
    AssistantToolCall,
    Chunk,
    Document,
    Library,
    Link,
    Revision,
    Todo,
    TodoList,
    now,
)


def article(owner, title="合成资料", body="第一段事实。\n第二段结论。", **extra):
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == owner))
        return invoke(db, Actor(owner, owner), "kb_create_article", {"library_id": library.id,
            "title": title + uuid4().hex[:6], "body": body, "format": "markdown", **extra}, str(uuid4()))


def start(client, monkeypatch, scope=None, conv=None):
    monkeypatch.setattr(runtime, "launch", lambda *_: None)
    model = connection(client)
    row = begin(client, model, modules=["knowledge", "todos", "finance"], conv=conv,
        source_scope=scope or {}, use_memory=False)
    return row


def tool(run_id, name, arguments):
    with transaction() as db:
        run = db.get(AssistantRun, run_id)
        tools = internal_tools(run.modules, run.source_scope)
    runtime.save_response(run_id, {"role": "assistant", "content": "", "tool_calls": [
        {"id": str(uuid4()), "name": name, "arguments": json.dumps(arguments)}]}, tools, 1)
    with transaction() as db:
        call = db.scalar(select(AssistantToolCall).where(AssistantToolCall.run_id == run_id).order_by(AssistantToolCall.ordinal.desc()).limit(1))
        identity = call.id
    runtime.internal_call(run_id, identity)
    with transaction() as db:
        return db.get(AssistantToolCall, identity).result


def proposal(client, run, document, *, edit=False):
    read = tool(run["id"], "kb_read_article", {"document_id": document["id"]})
    source = read["source_id"]
    value = {"title": "整理后的成果", "body": f"# 结果\n\n核对第一段。[[source:{source}]]", "source_ids": [source], "format": "markdown"}
    if edit:
        value.update(document_id=document["id"], expected_hash=document["content_hash"], expected_version=document["lifecycle_version"])
    result = tool(run["id"], "assistant_propose_document", value)
    row = client.get("/api/v1/assistant/artifacts/" + result["artifact_id"])
    assert row.status_code == 200, row.text
    return row.json(), source


def decision(client, row, operation, key=None, **extra):
    return client.post(f'/api/v1/assistant/artifacts/{row["id"]}/decision', json={
        "operation": operation, "confirmed": True, "expected_version": row["version"], "fingerprint": row["fingerprint"], **extra},
        headers={"Idempotency-Key": key or str(uuid4())})


def test_scope_filters_lists_reads_search_and_tools(client, user, monkeypatch):
    chosen, excluded = article(user), article(user)
    run = start(client, monkeypatch, {"mode": "documents", "document_ids": [chosen["id"]]})
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        actor = delegated_actor(db, row, "kb_list_documents")
        result = invoke(db, actor, "kb_list_documents", {})
        assert [item["id"] for item in result["items"]] == [chosen["id"]]
        assert result["total"] == 1
        names = {t["name"] for t in internal_tools(row.modules, row.source_scope)}
        assert "finance_summarize" not in names and "todo_list_items" not in names and "assistant_propose_todos" in names
        with pytest.raises(Problem):
            delegated_actor(db, row, "finance_summarize")
        with pytest.raises(Problem):
            invoke(db, delegated_actor(db, row, "kb_read_article"), "kb_read_article", {"document_id": excluded["id"]})
    with transaction() as db:
        for document in [chosen, excluded]:
            doc = db.get(Document, document["id"])
            doc.active_revision = "synthetic-revision"
            db.add(Revision(document_id=doc.id, revision=doc.active_revision, content_hash=doc.content_hash,
                parser_version="synthetic", model_revision="synthetic", chunk_count=1))
            db.add(Chunk(id=str(uuid4()), document_id=doc.id, revision=doc.active_revision,
                position=0, text="范围测试 evidence", location={"page_start": 2}))
    monkeypatch.setattr("knowledgecenter.embedding_provider.embed", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("offline fixture")))
    result = tool(run["id"], "kb_search", {"query": "范围测试"})
    assert result["degraded"] and {item["document_id"] for item in result["items"]} == {chosen["id"]}
    assert result["items"][0]["source_id"]


def test_scope_rejects_hidden_foreign_empty_and_external(client, user, monkeypatch):
    other = create_user("other-results", "synthetic-other-password")
    foreign, hidden = article(other), article(user, search_enabled=False)
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        SourceScope(mode="documents")
    monkeypatch.setattr(runtime, "launch", lambda *_: None)
    model = connection(client)
    conv = client.post("/api/v1/assistant/conversations", json={"id": str(uuid4())}).json()["id"]
    base = {"conversation_id": conv, "connection_id": model["id"], "prompt": "核对", "modules": ["knowledge"]}
    for doc in [foreign, hidden]:
        response = client.post("/api/v1/assistant/runs", json={**base, "source_scope": {"mode": "documents", "document_ids": [doc["id"]]}}, headers={"Idempotency-Key": str(uuid4())})
        assert response.status_code == 409
    visible = article(user)
    response = client.post("/api/v1/assistant/runs", json={**base, "source_scope": {"mode": "documents", "document_ids": [visible["id"]]}, "external_ids": [str(uuid4())]}, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 422


def test_sources_are_immutable_owned_and_revoked_at_read_time(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    value = tool(run["id"], "kb_read_article", {"document_id": doc["id"]})
    source = client.get("/api/v1/assistant/sources/" + value["source_id"]).json()
    assert source["text"] == "第一段事实。\n第二段结论。" and not source["historical"]
    with transaction() as db:
        invoke(db, Actor(user, user), "kb_update_article", {"document_id": doc["id"], "expected_hash": doc["content_hash"],
            "title": "更新后", "body": "新事实", "format": "markdown"}, str(uuid4()))
    old = client.get("/api/v1/assistant/sources/" + value["source_id"])
    assert old.status_code == 200 and old.json()["historical"] and old.json()["text"] == source["text"]
    other = create_user("other-citations", "synthetic-other-password")
    with transaction() as db:
        with pytest.raises(Problem):
            read_source(db, Actor(other, other), value["source_id"])
        db.get(Document, doc["id"]).search_enabled = False
    assert client.get("/api/v1/assistant/sources/" + value["source_id"]).status_code == 404
    assert client.get("/api/v1/assistant/runs/" + run["id"]).json()["sources"][0]["available"] is False


def test_proposal_is_inert_adoption_is_idempotent_and_uses_private_draft(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    result, source = proposal(client, run, doc)
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(ArticleDraft)) == 0
        assert db.scalar(select(func.count()).select_from(Document)) == 1
        from knowledgecenter.membership import storage_totals
        assert storage_totals(db, user)["artifact_bytes"] > 0
    data = {"operation": "draft", "confirmed": False, "expected_version": 1, "fingerprint": result["fingerprint"], "library_id": doc["library_id"]}
    assert client.post(f'/api/v1/assistant/artifacts/{result["id"]}/decision', json=data, headers={"Idempotency-Key": str(uuid4())}).status_code == 422
    adopted = decision(client, result, "draft", library_id=doc["library_id"])
    assert adopted.status_code == 200, adopted.text
    retry = decision(client, result, "draft", library_id=doc["library_id"])
    assert retry.json() == adopted.json()
    with transaction() as db:
        draft = db.get(ArticleDraft, adopted.json()["receipt"]["draft_id"])
        assert draft.owner_id == user and draft.state == "active" and source in draft.body
        assert db.scalar(select(func.count()).select_from(ArticleDraft)) == 1
        assert db.scalar(select(func.count()).select_from(Document)) == 1
        assert storage_totals(db, user)["artifact_bytes"] == 0
        assert db.get(AssistantArtifact, result["id"]).payload == {}


def test_edit_diff_conflict_reject_and_approval_binding(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    result, _ = proposal(client, run, doc, edit=True)
    assert result["diff"]["blocks"] and result["diff"]["title"]["after"] == "整理后的成果"
    invalid = {**result, "fingerprint": "a" * 64}
    assert decision(client, invalid, "draft", library_id=doc["library_id"]).status_code == 409
    with transaction() as db:
        db.get(Document, doc["id"]).lifecycle_version += 1
    assert decision(client, result, "draft", library_id=doc["library_id"]).status_code == 409
    refreshed = client.get("/api/v1/assistant/artifacts/" + result["id"]).json()
    assert refreshed["conflict"]
    assert decision(client, result, "reject").status_code == 200
    assert decision(client, result, "draft", library_id=doc["library_id"]).status_code == 409
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(ArticleDraft)) == 0


def test_unverified_cross_scope_sources_cannot_be_adopted(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    with pytest.raises(Problem) as error:
        tool(run["id"], "assistant_propose_document", {"title": "伪造来源", "body": "事实", "source_ids": [str(uuid4())]})
    assert error.value.code == "unverified_source"
    result, source = proposal(client, run, doc)
    with transaction() as db:
        db.get(Document, doc["id"]).search_enabled = False
    assert decision(client, result, "draft", library_id=doc["library_id"]).status_code == 404
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(ArticleDraft)) == 0


def test_todo_selection_confirm_concurrency_and_links(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    source = tool(run["id"], "kb_read_article", {"document_id": doc["id"]})["source_id"]
    result = tool(run["id"], "assistant_propose_todos", {"title": "行动建议", "items": [
        {"title": "核对第一项", "source_ids": [source], "due_date": "2027-01-01"},
        {"title": "不选择的事项"}, {"title": "补充资料", "source_ids": [source]}]})
    item = client.get("/api/v1/assistant/artifacts/" + result["artifact_id"]).json()
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Todo)) == 0
        list_id = db.scalar(select(TodoList.id).where(TodoList.owner_id == user))
    data = artifacts.ArtifactDecision(expected_version=item["version"], fingerprint=item["fingerprint"], operation="todos", confirmed=True, list_id=list_id, selected=[0, 2])
    def save(_):
        with transaction() as db:
            return artifacts.decide(db, Actor(user, user), item["id"], data, str(uuid4()))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, range(2)))
    assert results[0] == results[1]
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Todo)) == 2
        assert db.scalar(select(func.count()).select_from(Link)) == 2
        assert set(db.scalars(select(Todo.assignee_type))) == {"human"}


def test_scope_change_discards_old_answers_pins_and_checkpoint(client, user, monkeypatch):
    doc = article(user)
    first = start(client, monkeypatch)
    with transaction() as db:
        row = db.get(AssistantRun, first["id"])
        row.context = [{"role": "user", "content": "OUTSIDE_SCOPE_OLD_HISTORY"}, {"role": "assistant", "content": "OLD_ANSWER"}]
        row.state, row.finished_at = "completed", now()
        from knowledgecenter import assistant_memory as memory
        ctx = memory.context_row(db, user, row.conversation_id)
        ctx.pins = memory.seal(user, "pins", ctx.conversation_id, "OUTSIDE_SCOPE_PIN")
    second = start(client, monkeypatch, {"mode": "documents", "document_ids": [doc["id"]]}, conv=first["conversation_id"])
    from knowledgecenter.assistant_config import get_connection
    snap = context.prepare_snapshot(second["id"], get_connection(second["connection_id"]), [])
    serialized = json.dumps(snap, ensure_ascii=False)
    assert "OUTSIDE_SCOPE" not in serialized and "OLD_ANSWER" not in serialized
    with transaction() as db:
        row = db.get(AssistantRun, second["id"])
        db.get(Document, doc["id"]).search_enabled = False
        with pytest.raises(Problem):
            context.assert_fresh(db, row)


def test_chat_delete_keeps_saved_outputs_and_source_lineage(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    item, source = proposal(client, run, doc)
    adopted = decision(client, item, "draft", library_id=doc["library_id"]).json()
    unused = tool(run["id"], "kb_read_article", {"document_id": doc["id"]})["source_id"]
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        row.state, row.finished_at = "completed", now()
        db.get(AssistantConversation, row.conversation_id).archived = True
        version = db.get(AssistantConversation, row.conversation_id).version
    response = client.post("/api/v1/assistant/conversations/batch", json={"operation": "delete", "confirm_delete": True,
        "items": [{"id": run["conversation_id"], "expected_version": version}]}, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 200, response.text
    with transaction() as db:
        assert db.get(ArticleDraft, adopted["receipt"]["draft_id"]).state == "active"
        assert db.get(AssistantSource, source) and db.get(AssistantSource, unused) is None
    assert client.get("/api/v1/assistant/sources/" + source).status_code == 200
    assert client.get("/api/v1/assistant/artifacts/" + item["id"]).status_code == 404


def test_expiry_and_other_owner_cannot_adopt(client, user, monkeypatch):
    doc = article(user)
    run = start(client, monkeypatch)
    item, _ = proposal(client, run, doc)
    other = create_user("other-artifact", "synthetic-other-password")
    with transaction() as db:
        with pytest.raises(Problem):
            artifacts.owned(db, Actor(other, other), item["id"])
        db.get(AssistantArtifact, item["id"]).created_at = now() - timedelta(days=8)
    assert decision(client, item, "draft", library_id=doc["library_id"]).status_code == 409


def test_fake_model_reference_is_not_a_verified_citation(client, user, monkeypatch):
    run = start(client, monkeypatch)
    fake = str(uuid4())
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        row.blocks = [{"kind": "text", "text": f"错误引用[[source:{fake}]]"}]
        assert not for_run(db, row)
        assert capture(db, row, "todo_get_item", {"document_id": fake, "text": "伪造证据"}) == {"document_id": fake, "text": "伪造证据"}


def test_edit_proposal_requires_a_complete_preview(client, user, monkeypatch):
    doc = article(user, body="same\n" * 2001)
    run = start(client, monkeypatch)
    with pytest.raises(Problem) as error:
        tool(run["id"], "assistant_propose_document", {
            "title": "Too many lines", "body": "Short replacement", "format": "markdown",
            "document_id": doc["id"], "expected_hash": doc["content_hash"], "expected_version": doc["lifecycle_version"],
        })
    assert error.value.code == "preview_too_large"
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(AssistantArtifact)) == 0
