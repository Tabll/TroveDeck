"""One evidence contract for REST, SQL filtering, Qdrant, assistant tools and real MCP transport."""

import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from test_assistant_results import start, tool
from test_mcp_sdk import mcp_url as sdk_url

from knowledgecenter import embedding, embedding_provider, knowledge
from knowledgecenter.actions import invoke
from knowledgecenter.assistant_tools import RESULT_LIMIT
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantSource, Chunk, Document, Library, Revision, now

mcp_url = sdk_url


def make_doc(library, title, paragraphs, *, suffix="html", parent=None, labels=None, state="current"):
    with transaction() as db:
        doc = Document(
            library_id=library,
            title=title,
            source_path=f"{uuid4()}.{suffix}",
            labels=labels or [],
            parent_id=parent,
            content_hash="b" * 64,
            status="ready",
            search_enabled=state != "disabled",
            deleted_at=now() if state == "deleted" else None,
        )
        db.add(doc)
        db.flush()
        if state in ("stale", "pending"):
            doc.status = "queued"
        keys = []
        if state != "pending":
            doc.active_revision = uuid4().hex
            db.add(
                Revision(
                    document_id=doc.id,
                    revision=doc.active_revision,
                    parser_version="fixture",
                    model_revision="fixture",
                    chunk_count=len(paragraphs),
                    content_hash=None
                    if state == "unknown"
                    else ("a" * 64 if state == "stale" else doc.content_hash),
                )
            )
            for i, text in enumerate(paragraphs):
                key = embedding.chunk_id(doc.id, doc.active_revision, i)
                db.add(
                    Chunk(
                        id=key,
                        document_id=doc.id,
                        revision=doc.active_revision,
                        position=i,
                        text=text,
                        location={"paragraph": i + 1, "heading_path": ["指南"]},
                    )
                )
                keys.append(key)
        return doc.id, doc.active_revision, keys


@pytest.fixture
def library(read):
    return read("kb_list_libraries")["items"][0]["id"]


@pytest.fixture
def vector_recall(monkeypatch):
    calls, points, embeddings = [], [], []

    def embed(*args, **kwargs):
        embeddings.append((args, kwargs))
        return {"vectors": [{"dense": [1.0], "sparse": {"indices": [1], "values": [1.0]}}]}

    def query_points(**options):
        calls.append(options)
        return SimpleNamespace(points=[SimpleNamespace(id=key) for key in points[: options["limit"]]])

    monkeypatch.setattr(knowledge, "qdrant", lambda: SimpleNamespace(query_points=query_points))
    monkeypatch.setattr(embedding_provider, "embed", embed)
    return points, calls, embeddings


def test_title_never_replaces_the_winning_section_or_creates_a_citation(library, read, vector_recall):
    doc, _, keys = make_doc(
        library, "异地退货", ["前文 " + str(i) for i in range(7)] + ["外省订单可在七天内提出申请。"]
    )
    other, _, _ = make_doc(library, "异地退货附件", ["无关段落"])
    points, calls, embeddings = vector_recall
    points.extend(reversed(keys))
    result = read("kb_search", {"query": "异地退货", "top_k": 1})
    (item,) = result["items"]
    assert item["document_id"] == doc and item["chunk_id"] == keys[7]
    assert item["location"]["chunk_position"] == 8 and item["match_reasons"] == ["vector", "title"]
    assert item["source_hash"] == "b" * 64 and item["freshness"] == "current"
    assert len(calls) == len(embeddings) == 1
    assert [d["document_id"] for d in result["title_matches"]] == [other]
    literal = read("kb_search", {"query": "异地退货", "intent": "exact"})
    assert not literal["items"] and len(literal["title_matches"]) == 2
    assert all("text" not in item and "chunk_id" not in item for item in literal["title_matches"])
    assert literal["mode"] == "text-only" and not literal["degraded"]
    assert len(calls) == len(embeddings) == 1


def test_semantic_headings_cannot_exhaust_a_documents_evidence_budget(library, read, vector_recall):
    _, _, keys = make_doc(library, "指南", ["网点", "运费", "发货", "个人偏好由买家承担。"])
    with transaction() as db:
        for key in keys[:3]:
            db.get(Chunk, key).location = {"kind": "heading"}
    vector_recall[0].extend(keys)
    hit = read("kb_search", {"query": "不喜欢颜色退回谁付钱？", "top_k": 1})["items"][0]
    assert hit["chunk_id"] == keys[3]
    exact = read("kb_search", {"query": "运费", "intent": "exact"})["items"]
    assert [item["chunk_id"] for item in exact] == [keys[1]]


@pytest.mark.parametrize("stale_count", [79, 80, 160])
def test_bounded_refill_reuses_the_embedding(library, read, vector_recall, stale_count):
    _, _, keys = make_doc(library, "索引", ["唯一能核验的片段"])
    points, calls, embeddings = vector_recall
    points.extend([str(uuid4()) for _ in range(stale_count)] + keys)
    result = read("kb_search", {"query": "semantic only"})
    assert [item["chunk_id"] for item in result["items"]] == (keys if stale_count < 160 else [])
    assert result["candidate_limit_reached"] == (stale_count == 160)
    assert [call["limit"] for call in calls] == [80, 160]
    assert all(p.limit == c["limit"] and p.filter == c["query_filter"] for c in calls for p in c["prefetch"])
    assert len(embeddings) == 1


def test_cross_scope_points_and_hidden_descendants_fail_closed(library, read, call, user, vector_recall):
    other = call("kb_create_library", {"name": "Other"}).json()["id"]
    root, _, _ = make_doc(library, "root", ["不含关键词"])
    target, _, keys = make_doc(library, "目标", ["CL_042% alarm"], parent=root, labels=["Manual", "v1"])
    hidden, _, disabled = make_doc(library, "Hidden", ["CL_042%"], parent=root, state="disabled")
    _, _, invisible = make_doc(library, "Below hidden", ["CL_042%"], parent=hidden, labels=["Manual", "v1"])
    _, _, deleted = make_doc(library, "Deleted", ["CL_042%"], parent=root, state="deleted")
    _, _, cross = make_doc(other, "Outside", ["CL_042%"], labels=["Manual", "v1"])
    _, _, wrong_type = make_doc(
        library, "PDF", ["CL_042%"], parent=root, labels=["Manual", "v1"], suffix="pdf"
    )
    _, _, wrong_label = make_doc(library, "Tag", ["CL_042%"], parent=root, labels=["Manual"])
    _, _, unrelated = make_doc(library, "Sibling", ["CL_042%"], labels=["Manual", "v1"])
    points, calls, embeddings = vector_recall
    # The mock deliberately ignores the prefilter. SQL is the final authority in both paths.
    points.extend(disabled + invisible + deleted + cross + wrong_type + wrong_label + unrelated + keys)
    filters = {
        "ancestor_id": root,
        "formats": ["html"],
        "labels": ["Manual", "v1"],
        "updated_since": (now() - timedelta(days=1)).isoformat(),
    }
    payload = {"query": "cl_042%", "library_ids": [library], "filters": filters}
    result = read("kb_search", payload)
    assert [row["chunk_id"] for row in result["items"]] == keys
    assert result["items"][0]["match_reasons"] == ["text", "vector"]
    assert not result["title_matches"] and result["coverage"]["total"] == 1
    assert calls[0]["query_filter"].must[1].match.any == [target]
    assert read("kb_list_documents", {"filters": filters, "query": "目标"})["total"] == 1
    for request in [
        {**payload, "library_ids": []},
        {**payload, "library_ids": [other]},
        {**payload, "filters": {"ancestor_id": hidden}},
        {**payload, "filters": {"updated_since": (now() + timedelta(days=1)).isoformat()}},
    ]:
        assert read("kb_search", request)["coverage"]["total"] == 0
    with transaction() as db:
        actor = Actor(
            user,
            "assistant",
            kind="assistant",
            delegated_action="kb_search",
            scopes={"kb:read": ["*"]},
            document_scope={"mode": "documents", "document_ids": [target]},
        )
        # An allowed leaf cannot be reached through an out-of-scope ancestor.
        assert not invoke(db, actor, "kb_search", payload)["items"]
        assert len(embeddings) == 1
        result = invoke(db, actor, "kb_search", {"query": "cl_042%"})
        assert [row["document_id"] for row in result["items"]] == [target]
        assert calls[-1]["query_filter"].must[1].match.any == [target]


def test_literal_diversity_determinism_and_wildcards(library, read, vector_recall):
    one, _, _ = make_doc(library, "A", ["CL_042% matched"] * 120)
    two, _, _ = make_doc(library, "B", ["CL_042% another"])
    make_doc(library, "C", ["CL0042 wildcard decoy"])
    payload = {"query": "cl_042%", "intent": "exact"}
    first = read("kb_search", payload)
    assert [item["document_id"] for item in first["items"]] == [one, two, one, one]
    assert first["candidate_limit_reached"]
    assert first == read("kb_search", payload)
    assert not vector_recall[2]


def test_scope_all_does_not_materialize_every_permitted_id_and_titles_report_limit(
    library, user, vector_recall
):
    for n in range(3):
        make_doc(library, f"ref {n}", ["example"])
    with transaction() as db:
        actor = Actor(
            user,
            "assistant",
            kind="assistant",
            delegated_action="kb_search",
            scopes={"kb:read": ["*"]},
            document_scope={"mode": "all"},
        )
        result = invoke(db, actor, "kb_search", {"query": "ref", "top_k": 2})
    assert len(result["title_matches"]) == 2 and result["candidate_limit_reached"]
    assert not result["items"]
    assert [field.key for field in vector_recall[1][0]["query_filter"].must] == ["library_id"]


def test_stale_coverage_neighbors_unknown_hash_and_rejection(client, library, read, vector_recall):
    doc, revision, keys = make_doc(library, "草木", ["前文", "七天", "后文"], state="stale")
    make_doc(library, "待处理", [], state="pending")
    unknown, _, _ = make_doc(library, "旧档", ["字节"], state="unknown")
    result = read("kb_search", {"query": "七天"})
    assert result["coverage"] == {
        "total": 3,
        "indexed": 2,
        "stale": 1,
        "unknown": 1,
        "current": 0,
        "failed": 0,
    }
    (item,) = result["items"]
    assert item["historical"] and item["is_active_revision"] and item["freshness"] == "stale"
    assert item["status"] == "queued"
    payload = {"document_id": doc, "revision": revision, "chunk_id": keys[1], "neighbors": 1}
    neighbors = read("kb_read_chunk", payload)["items"]
    assert [row["text"] for row in neighbors] == ["前文", "七天", "后文"]
    assert all(row["freshness"] == "stale" and row["indexed_at"] == item["indexed_at"] for row in neighbors)
    assert read("kb_read_document", {"document_id": unknown})["items"][0]["freshness"] == "unknown"
    with transaction() as db:
        original = db.get(Document, doc)
        original.updated_at = now() + timedelta(days=1)
        original.status = "failed"
        actor = Actor(db.get(Library, library).owner_id, "human")
        for mismatch in [{"revision": "bad"}, {"document_id": unknown}]:
            with pytest.raises(Problem, match="片段不存在"):
                invoke(db, actor, "kb_read_chunk", {**payload, **mismatch})
    assert read("kb_read_chunk", payload)["items"][1]["indexed_at"] == item["indexed_at"]
    assert read("kb_search", {"query": "未匹配"})["coverage"]["failed"] == 1


def test_real_mcp_can_follow_scoped_hits_but_cannot_reopen_revoked_evidence(client, call, library, mcp_url):
    doc_id, revision, keys = make_doc(library, "合成资料", ["开头", "查询 CL-042", "结尾"], labels=["演示"])
    other = call("kb_create_library", {"name": "Other"}).json()["id"]
    make_doc(other, "越界", ["查询 CL-042"])
    make_doc(library, "仅阅读", ["查询 CL-042"], state="disabled")
    access = client.post(
        "/api/v1/clients", json={"name": "Evidence SDK", "scopes": {"kb:read": [library]}}
    ).json()

    async def exercise():
        async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + access["token"]}) as http:
            async with Client(
                streamable_http_client(mcp_url, http_client=http), mode="auto", cache=None
            ) as sdk:
                tools = {tool.name: tool for tool in (await sdk.list_tools()).tools}
                assert set(tools) == {
                    "kb_list_libraries",
                    "kb_status",
                    "kb_read_document",
                    "kb_read_chunk",
                    "kb_search",
                }
                assert "filters" in tools["kb_search"].input_schema["properties"]
                assert "document_id" in tools["kb_read_chunk"].input_schema["properties"]
                payload = {
                    "query": "CL-042",
                    "intent": "exact",
                    "library_ids": [library, other],
                    "filters": {"labels": ["演示"], "formats": ["html"]},
                }
                response = await sdk.call_tool("kb_search", payload)
                assert not response.is_error and response.structured_content["coverage"]["total"] == 1
                (hit,) = response.structured_content["items"]
                assert hit["chunk_id"] == keys[1] and hit["freshness"] == "current"
                location = {"document_id": doc_id, "revision": revision, "chunk_id": keys[1], "neighbors": 1}
                result = await sdk.call_tool("kb_read_chunk", location)
                assert [row["chunk_id"] for row in result.structured_content["items"]] == keys
                call(
                    "kb_update_document",
                    {
                        "document_id": doc_id,
                        "expected_version": 1,
                        "expected_hash": "b" * 64,
                        "search_enabled": False,
                    },
                )
                assert (await sdk.call_tool("kb_read_chunk", location)).is_error
                blocked = await sdk.call_tool("kb_search", {"query": "CL-042", "intent": "exact"})
                assert blocked.structured_content["coverage"]["total"] == 0
                assert (
                    not blocked.structured_content["items"]
                    and not blocked.structured_content["title_matches"]
                )

    try:
        asyncio.run(exercise())
    finally:
        assert client.delete("/api/v1/clients/" + access["id"]).status_code == 200


@pytest.mark.parametrize(
    "format, body, quarantine",
    [
        ("markdown", "api_key = " + "example" * 3, False),
        ("html", "<p>api_<strong>key</strong> = " + "example" * 3 + "</p>", False),
        ("html", "<p>合成隔离状态，正文不包含敏感特征。</p>", True),
    ],
)
def test_assistant_checking_current_article_cannot_bypass_import_screening(
    client, library, call, read, monkeypatch, format, body, quarantine
):
    doc = call(
        "kb_create_article",
        {"library_id": library, "format": format, "title": "合成识别用例", "body": body},
    ).json()
    if quarantine:
        with transaction() as db:
            db.get(Document, doc["id"]).status = "quarantined"
    run = start(client, monkeypatch, {"mode": "documents", "document_ids": [doc["id"]]})
    with pytest.raises(Problem) as error:
        tool(run["id"], "kb_read_article", {"document_id": doc["id"]})
    assert error.value.code == "quarantined_sensitive"
    with transaction() as db:
        assert not db.scalar(select(AssistantSource.id).where(AssistantSource.run_id == run["id"]))
    # The owner can still correct the original using the human editor.
    assert read("kb_read_article", {"document_id": doc["id"]})["body"] == body


def test_assistant_issues_only_complete_paged_citations(client, library, monkeypatch):
    doc, revision, keys = make_doc(library, "长资料", [str(i) + "说明" * 140 for i in range(30)])
    with transaction() as db:
        for key in keys:
            db.get(Chunk, key).location = {
                "heading_path": ["目录" * 38] * 6,
                "paragraph": keys.index(key) + 1,
            }
    run = start(client, monkeypatch, {"mode": "documents", "document_ids": [doc]})
    seen = []
    while len(seen) < len(keys):
        page = tool(
            run["id"], "kb_read_document", {"document_id": doc, "revision": revision, "cursor": len(seen)}
        )
        assert "preview" not in page and len(json.dumps(page, ensure_ascii=False)) <= RESULT_LIMIT
        assert page["revision"] == revision and page["items"]
        assert all(item["source_id"] in item["citation"] for item in page["items"])
        seen.extend(item["chunk_id"] for item in page["items"])
        assert seen == keys[: len(seen)]
        with transaction() as db:
            recorded = list(db.scalars(select(AssistantSource).where(AssistantSource.run_id == run["id"])))
            assert sorted(item.reference["chunk_id"] for item in recorded) == sorted(seen)
        if len(seen) < len(keys):
            assert page["next_cursor"] == len(seen) and page["source_notice"]
        else:
            assert page["next_cursor"] is None
    assert len(page["items"]) < len(keys)


def test_assistant_only_cites_retrieved_evidence_and_refreshes_on_replay(client, library, monkeypatch):
    doc, revision, keys = make_doc(library, "条款", ["签收", "期限七天", "附件"], labels=["政策"])
    title, _, _ = make_doc(library, "期限七天", ["无关"], labels=["政策"])
    run = start(client, monkeypatch)
    result = tool(
        run["id"], "kb_search", {"query": "期限七天", "intent": "exact", "filters": {"labels": ["政策"]}}
    )
    (item,) = result["items"]
    (nav,) = result["title_matches"]
    assert nav["document_id"] == title and "source_id" not in nav
    assert item["source_id"] in item["citation"] and item["freshness"] == "current"
    endpoint = "/api/v1/assistant/sources/" + item["source_id"]
    with transaction() as db:
        current = db.get(Document, doc)
        current.content_hash = "c" * 64
        current.status = "queued"
    replay = client.get(endpoint).json()
    assert replay["document_id"] == doc and replay["revision"] == revision and replay["chunk_id"] == keys[1]
    assert replay["freshness"] == "stale" and replay["historical"] and replay["is_active_revision"]
    assert replay["text"] == "期限七天" and replay["location"]["chunk_position"] == 2
    assert [row["text"] for row in replay["context"]] == ["签收", "期限七天", "附件"]
    with transaction() as db:
        db.get(Document, doc).search_enabled = False
    assert client.get(endpoint).status_code == 404
    sources = client.get("/api/v1/assistant/runs/" + run["id"]).json()["sources"]
    assert len(sources) == 1 and not sources[0]["available"] and sources[0]["title"] != "条款"
