"""Exercise the actual embedding quota transactions inside an assistant search."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from test_assistant import begin, connection, post_stop, response, scripted, wait_run
from test_assistant_results import article, start, tool
from test_embedding import create_profile
from test_membership import free

from knowledgecenter import (
    assistant_memory,
    embedding,
    embedding_config,
    embedding_provider,
    knowledge,
    metering,
)
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.common import Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AssistantRun,
    AssistantSource,
    AssistantToolCall,
    Audit,
    Chunk,
    Document,
    EmbeddingProfile,
    TokenCharge,
    User,
    WebSession,
)

QUERY = "合成园艺资料"
VECTOR = [1.0] + [0.0] * 31


@pytest.fixture
def search_index(client, user, monkeypatch):
    # Keep the real provider adapter, quota reservation, settlement and SQL permission checks.
    requests = []

    async def provider(config, secret, items, purpose):
        requests.append((purpose, items))
        return {"vectors": [{"dense": VECTOR}], "usage": {"prompt_tokens": 7}}

    monkeypatch.setattr(embedding_provider, "cloud_embed", provider)
    profile = create_profile(client)
    requests.clear()
    with transaction(vault=True) as db:
        target = embedding_config.descriptor(db.get(EmbeddingProfile, profile["id"]), "search_fixture")
    doc_id = article(user)["id"]
    chunk_id = str(uuid4())
    with transaction() as db:
        embedding.fence(db, exclusive=True).current = target
        doc = db.get(Document, doc_id)
        doc.active_revision = "synthetic"
        db.add(
            Chunk(
                id=chunk_id,
                document_id=doc_id,
                revision=doc.active_revision,
                position=0,
                text="温室的浇水方法",
                location={},
            )
        )
        payload = {"library_id": doc.library_id, "document_id": doc_id}
    index = QdrantClient(":memory:")
    index.create_collection(
        target["collection"],
        vectors_config={
            "dense": qm.VectorParams(size=len(VECTOR), distance=qm.Distance.COSINE),
        },
    )
    index.upsert(
        target["collection"], [qm.PointStruct(id=chunk_id, vector={"dense": VECTOR}, payload=payload)]
    )
    monkeypatch.setattr(knowledge, "qdrant", lambda: index)

    # Bound both nested transactions so that a regression fails instead of wedging the test runner.
    conflicts = []

    def bounded(operation):
        def run(db, *args, **kwargs):
            db.execute(text("SET LOCAL statement_timeout = '5s'"))
            try:
                return operation(db, *args, **kwargs)
            except OperationalError as exc:
                conflicts.append(exc.orig.sqlstate)
                raise

        return run

    monkeypatch.setattr(metering, "reserve", bounded(metering.reserve))
    monkeypatch.setattr(metering, "settle", bounded(metering.settle))
    try:
        yield doc_id, requests, conflicts
    finally:
        index.close()


def test_list_then_search_reaches_embedding_and_settles_once(client, user, monkeypatch, search_index):
    doc_id, requests, conflicts = search_index
    chats = scripted(
        monkeypatch,
        [
            response("", [("kb_list_libraries", {}), ("kb_search", {"query": QUERY, "library_ids": None})]),
            response("找到了"),
        ],
    )
    run = begin(client, connection(client), "在知识库中搜索园艺资料", modules=["knowledge"])
    answer = wait_run(client, run["id"])
    assert conflicts == []
    assert answer["state"] == "completed" and len(chats) == 2
    assert requests == [("query", [{"text": QUERY}])]
    with transaction() as db:
        call = db.scalars(
            select(AssistantToolCall).where(
                AssistantToolCall.run_id == run["id"], AssistantToolCall.name == "kb_search"
            )
        ).one()
        assert call.state == "completed"
        assert call.result["mode"] == "semantic" and not call.result["degraded"]
        (hit,) = call.result["items"]
        assert hit["document_id"] == doc_id and hit["source_id"] == answer["sources"][0]["id"]
        audit = db.scalars(
            select(Audit).where(Audit.action == "assistant.tool_completed", Audit.object_id == call.id)
        ).one()
        assert audit.actor_id == "assistant:" + run["id"] and audit.owner_id == user
        charge = db.scalars(select(TokenCharge).where(TokenCharge.source == "embedding")).one()
        assert (charge.owner_id, charge.state, charge.charged_tokens) == (user, "settled", 7)


@pytest.mark.parametrize("rejected_retry", [False, True])
def test_retry_after_search_timeout_offers_reads_before_the_model(
    client, user, monkeypatch, search_index, rejected_retry
):
    doc_id, requests, conflicts = search_index
    modules = ["knowledge", "todos", "finance", "calendar"]
    model = connection(client)

    def timeout():
        yield from ()
        raise TimeoutError

    plan = [("kb_search", {"query": QUERY}), ("kb_list_documents", {})]
    chats = scripted(
        monkeypatch,
        [
            response("", [("kb_list_libraries", {}), plan[0]]),
            timeout(),
            *(
                [response("", [plan[0], ("kb_create_library", {"name": "Not offered"})])]
                if rejected_retry
                else []
            ),
            response("", plan),
            response("找到了"),
        ],
    )
    first = begin(client, model, "在知识库搜索园艺资料", modules=modules)
    prior = wait_run(client, first["id"])
    assert prior["error_code"] == "timeout"
    conv = prior["conversation_id"]
    if rejected_retry:
        rejected = begin(client, model, "再试一次", modules=modules, conv=conv)
        failed = wait_run(client, rejected["id"])
        assert failed["error_code"] == "tool_forbidden"
        with transaction() as db:
            assert not db.scalar(select(AssistantToolCall).where(AssistantToolCall.run_id == rejected["id"]))
    assert len(requests) == 1
    offset = len(chats)
    retry = begin(client, model, "请再试一下。", modules=modules, conv=conv)
    done = wait_run(client, retry["id"])
    offered = chats[offset]["tools"]
    assert {"kb_search", "kb_list_documents"} <= {t["name"] for t in offered}
    assert all(not t["approval"] for t in offered)
    assert done["state"] == "completed" and len(chats) == offset + 2
    assert chats[offset + 1]["tools"] == offered
    assert conflicts == [] and requests == [("query", [{"text": QUERY}])] * 2
    with transaction() as db:
        calls = list(
            db.scalars(
                select(AssistantToolCall)
                .where(AssistantToolCall.run_id == retry["id"])
                .order_by(AssistantToolCall.ordinal)
            )
        )
        assert [(c.name, c.state) for c in calls] == [(name, "completed") for name, _ in plan]
        assert calls[0].result["mode"] == "semantic" and calls[0].result["items"][0]["document_id"] == doc_id
        charges = db.scalars(select(TokenCharge).where(TokenCharge.source == "embedding"))
        assert [(c.state, c.charged_tokens) for c in charges] == [("settled", 7)] * 2


@pytest.mark.parametrize("interrupt", ["stop", "memory", "logout", "timeout"])
def test_inflight_search_is_interruptible_and_discards_late_results(
    client, user, monkeypatch, search_index, interrupt
):
    doc_id, requests, conflicts = search_index
    run = start(client, monkeypatch, {"mode": "documents", "document_ids": [doc_id]})
    run_id = run["id"]
    entered, resume = Event(), Event()
    provider = embedding_provider.cloud_embed

    async def suspended(*args):
        entered.set()
        assert resume.wait(10)
        return await provider(*args)

    monkeypatch.setattr(embedding_provider, "cloud_embed", suspended)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(tool, run_id, "kb_search", {"query": QUERY})
        try:
            assert entered.wait(8)
            with transaction() as db:
                # No account, run or tool row is locked across provider I/O.
                db.get(User, user, with_for_update={"nowait": True})
                row = db.get(AssistantRun, run_id, with_for_update={"nowait": True})
                call = db.scalar(
                    select(AssistantToolCall)
                    .where(AssistantToolCall.run_id == run_id)
                    .with_for_update(nowait=True)
                )
                assert call.state == "executing"
                assert (
                    db.scalar(select(TokenCharge.state).where(TokenCharge.source == "embedding"))
                    == "reserved"
                )
            with pytest.raises(Problem):
                runtime.internal_call(run_id, call.id)
            if interrupt == "stop":
                assert post_stop(client, run_id)["state"] == "canceled"
            elif interrupt == "timeout":
                runtime.finish_run(run_id, "failed", "timeout", "timeout")
            else:
                with transaction() as db:
                    if interrupt == "memory":
                        assistant_memory.invalidate(db, user)
                    else:
                        db.delete(db.get(WebSession, row.session_hash))
        finally:
            resume.set()
        with pytest.raises(Problem) as error:
            pending.result(timeout=8)
        assert error.value.code == ("session_expired" if interrupt == "logout" else "run_stopped")

    assert not conflicts and requests == [("query", [{"text": QUERY}])]
    with transaction() as db:
        charge = db.scalars(select(TokenCharge).where(TokenCharge.source == "embedding")).one()
        assert (charge.state, charge.charged_tokens) == ("settled", 7)
        assert not db.scalar(select(AssistantSource).where(AssistantSource.run_id == run_id))
        assert not db.scalar(
            select(Audit).where(Audit.action == "assistant.tool_completed", Audit.object_id == call.id)
        )
        if interrupt != "logout":
            stored = db.get(AssistantToolCall, call.id)
            assert stored.state == "canceled" and stored.result["canceled"] and "items" not in stored.result


def test_real_quota_contention_falls_back_before_dispatch(read, user, search_index):
    _, requests, conflicts = search_index
    with ThreadPoolExecutor() as pool, transaction() as holder:
        holder.get(User, user, with_for_update=True)
        result = pool.submit(read, "kb_search", {"query": "浇水"}).result(timeout=8)
    assert conflicts == ["55P03"] and not requests
    assert result["degraded"] and result["mode"] == "text-only" and len(result["items"]) == 1
    with transaction() as db:
        assert not db.scalar(select(TokenCharge).where(TokenCharge.source == "embedding"))


def test_search_cannot_bypass_quota(client, user, monkeypatch, search_index):
    _, requests, conflicts = search_index
    run = start(client, monkeypatch)
    with transaction() as db:
        free(db, user, token_limit=1)
    result = tool(run["id"], "kb_search", {"query": "浇水"})
    assert result["degraded"] and result["mode"] == "text-only"
    assert not requests and not conflicts
    with transaction() as db:
        assert not db.scalar(select(TokenCharge).where(TokenCharge.source == "embedding"))


def test_scope_revoked_between_claim_and_dispatch(client, monkeypatch, search_index):
    doc_id, requests, _ = search_index
    run = start(client, monkeypatch, {"mode": "documents", "document_ids": [doc_id]})
    execute = runtime._execute_search

    def revoke(*args):
        with transaction() as db:
            db.get(Document, doc_id).search_enabled = False
        return execute(*args)

    monkeypatch.setattr(runtime, "_execute_search", revoke)
    with pytest.raises(Problem) as error:
        tool(run["id"], "kb_search", {"query": QUERY})
    assert error.value.code == "source_scope_invalid" and not requests


def test_lost_provider_reply_keeps_unknown_charge_and_text_fallback(client, monkeypatch, search_index):
    async def lost(*args):
        raise TimeoutError

    monkeypatch.setattr(embedding_provider, "cloud_embed", lost)
    run = start(client, monkeypatch)
    result = tool(run["id"], "kb_search", {"query": "浇水"})
    assert result["degraded"] and result["mode"] == "text-only" and result["items"][0]["source_id"]
    with transaction() as db:
        charge = db.scalars(select(TokenCharge).where(TokenCharge.source == "embedding")).one()
        assert charge.state == "unknown" and charge.charged_tokens == charge.reserved_tokens > 0
