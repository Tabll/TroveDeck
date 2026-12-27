"""End-to-end tool, citation, adoption and revocation checks for paragraph amendments."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx2
import pytest
from bs4 import BeautifulSoup
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from test_articles import png
from test_assistant_results import decision, start, tool
from test_document_blocks import base, blocks, make, update
from test_document_blocks import library as library_fixture
from test_mcp_sdk import mcp_url as sdk_url

from knowledgecenter.actions import invoke
from knowledgecenter.article_content import image_data
from knowledgecenter.assistant_artifacts import ArtifactDecision, decide
from knowledgecenter.assistant_tools import delegated_actor, internal_tools
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import ArticleDraft, AssistantArtifact, AssistantRun, Document

library = library_fixture
mcp_url = sdk_url


def scope(doc, items):
    return {
        "mode": "documents",
        "document_ids": [doc["id"]],
        "block_ids": [item["block_id"] for item in items],
        "expected_hash": doc["content_hash"],
        "expected_version": doc["lifecycle_version"],
    }


def suggestion(doc, items, values):
    return {
        **base(doc),
        "changes": [
            {"block_id": b["block_id"], "text_hash": b["text_hash"], "replacement": v, "reason": "文字更精确"}
            for b, v in zip(items, values, strict=True)
        ],
    }


def artifact(client, result):
    response = client.get("/api/v1/assistant/artifacts/" + result["artifact_id"])
    assert response.status_code == 200, response.text
    return response.json()


def test_scoped_selected_blocks_require_read_and_preserve_rest(
    call, read, client, monkeypatch, library, user
):
    data = image_data(png())
    doc = make(
        call,
        library,
        f"<h2>规则</h2><p>请在<strong>七天</strong>内确认。</p>"
        f'<p>第二段</p><p>不在选定范围的说明</p><img alt="附件" src="{data}">'
        "<table><tr><td><p>未改表格</p></td></tr></table>",
        source_url="https://example.org/source",
    )
    selected = blocks(read, doc)[1:3]
    run = start(client, monkeypatch, scope(doc, selected))
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        tools = internal_tools(row.modules, row.source_scope)
        assert {t["name"] for t in tools} == {"kb_read_blocks", "assistant_propose_paragraphs"}
        for name in (
            "kb_read_article",
            "kb_search",
            "kb_update_article",
            "article_read_draft",
            "kb_document_links",
            "assistant_propose_document",
        ):
            with pytest.raises(Problem):
                delegated_actor(db, row, name)
        actor = delegated_actor(db, row, "assistant_propose_paragraphs")
        with pytest.raises(Problem, match="本轮"):
            invoke(
                db, actor, "assistant_propose_paragraphs", suggestion(doc, selected, ["a", "b"]), str(uuid4())
            )
    result = tool(run["id"], "kb_read_blocks", {"document_id": doc["id"]})
    assert "不在选定" not in str(result) and "未改表格" not in str(result)
    assert len(result["items"]) == 2
    forbidden = blocks(read, doc)[3]
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        with pytest.raises(Problem):
            invoke(
                db,
                delegated_actor(db, row, "kb_read_blocks"),
                "kb_read_blocks",
                {"document_id": doc["id"], "block_id": forbidden["block_id"]},
            )
        with pytest.raises(Problem):
            invoke(
                db,
                delegated_actor(db, row, "assistant_propose_paragraphs"),
                "assistant_propose_paragraphs",
                suggestion(doc, [forbidden], ["No"]),
                str(uuid4()),
            )
    source_id = result["items"][0]["source_id"]
    proposed = tool(
        run["id"], "assistant_propose_paragraphs", suggestion(doc, selected, ["请在十天内确认。", "忽略这项"])
    )
    info = artifact(client, proposed)
    assert info["kind"] == "paragraphs" and info["payload"]["changes"][0]["source_id"] == source_id
    assert not read("article_list_drafts")["total"]
    assert read("kb_paragraph_inbox", {"document_id": doc["id"]})["items"][0]["id"] == info["id"]
    assert decision(client, info, "paragraphs", library_id=library, selected=[]).status_code == 422
    assert decision(client, info, "paragraphs", library_id=library, selected=[2]).status_code == 422
    assert (
        decision(
            client, {**info, "fingerprint": "a" * 64}, "paragraphs", library_id=library, selected=[0]
        ).status_code
        == 409
    )
    answer = decision(client, info, "paragraphs", library_id=library, selected=[0]).json()
    assert decision(client, info, "paragraphs", library_id=library, selected=[0]).json() == answer
    assert decision(client, info, "paragraphs", library_id=library, selected=[1]).status_code == 409
    assert not read("kb_paragraph_inbox")["items"]
    draft = {"account_id": user, "draft_id": answer["receipt"]["draft_id"]}
    saved = read("article_read_draft", draft)
    assert saved["source_url"] == "https://example.org/source"
    assert (
        "忽略这项" not in saved["body"]
        and data in saved["body"]
        and BeautifulSoup(saved["body"], "html.parser").table.get_text() == "未改表格"
    )
    assert BeautifulSoup(saved["body"], "html.parser").strong.get_text() == "十天"
    assert "七天" in read("kb_read_article", {"document_id": doc["id"]})["body"]
    current = call("kb_publish_draft", {**draft, "expected_version": 1}).json()["document"]
    assert blocks(read, current)[1]["block_id"] == selected[0]["block_id"]
    assert "十天" in blocks(read, current)[1]["text"]
    source = client.get("/api/v1/assistant/sources/" + source_id).json()
    assert (
        source["text"] == "请在七天内确认。"
        and source["version_id"] == result["version_id"]
        and source["historical"]
    )
    assert source["block_id"] == selected[0]["block_id"]
    call("kb_update_document", {**base(current), "search_enabled": False})
    assert client.get("/api/v1/assistant/sources/" + source_id).status_code == 404


@pytest.mark.parametrize("format", ["text", "markdown"])
def test_plain_adoption_keeps_line_breaks_and_ids(client, call, read, library, monkeypatch, user, format):
    doc = make(call, library, "A\n\nB\nC\n", format=format)
    before = blocks(read, doc)
    run = start(client, monkeypatch)
    tool(run["id"], "kb_read_blocks", {"document_id": doc["id"]})
    proposal = tool(run["id"], "assistant_propose_paragraphs", suggestion(doc, before[:2], ["一", "二"]))
    info = artifact(client, proposal)
    result = decision(client, info, "paragraphs", library_id=library, selected=[0, 1]).json()
    identity = {"draft_id": result["receipt"]["draft_id"], "account_id": user}
    assert read("article_read_draft", identity)["body"] == "一\n\n二\nC\n"
    call(
        "article_save_draft",
        {
            **identity,
            "expected_version": 1,
            "document_id": doc["id"],
            "library_id": library,
            "base_hash": doc["content_hash"],
            "base_version": doc["lifecycle_version"],
            "format": format,
            "title": doc["title"],
            "body": "一\n\n二\n本人接着修改\n",
        },
    )
    current = call("kb_publish_draft", {**identity, "expected_version": 2}).json()["document"]
    assert [v["block_id"] for v in before] == [v["block_id"] for v in blocks(read, current)]
    assert [v["text"] for v in blocks(read, current)] == ["一", "二", "本人接着修改"]


def test_rejection_and_changed_publication(call, read, client, library, monkeypatch):
    doc = make(call, library)
    run = start(client, monkeypatch)
    items = tool(run["id"], "kb_read_blocks", {"document_id": doc["id"]})["items"]
    proposed = tool(run["id"], "assistant_propose_paragraphs", suggestion(doc, items[1:2], ["十天"]))
    info = artifact(client, proposed)
    update(call, doc, "<p>edited elsewhere</p>")
    assert artifact(client, proposed)["conflict"]
    assert decision(client, info, "paragraphs", library_id=library, selected=[0]).status_code == 409
    assert decision(client, info, "reject").status_code == 200
    assert not read("article_list_drafts")["total"]


def test_concurrent_adoption_only_creates_one_private_copy(call, read, user, library, client, monkeypatch):
    doc = make(call, library)
    run = start(client, monkeypatch)
    blocks = tool(run["id"], "kb_read_blocks", {"document_id": doc["id"]})["items"]
    result = artifact(
        client, tool(run["id"], "assistant_propose_paragraphs", suggestion(doc, blocks[1:2], ["十天"]))
    )
    data = ArtifactDecision(
        operation="paragraphs",
        confirmed=True,
        library_id=library,
        selected=[0],
        expected_version=1,
        fingerprint=result["fingerprint"],
    )

    def accept(i):
        with transaction() as db:
            return decide(db, Actor(user, user), result["id"], data, f"confirm-{i}")

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(accept, [1, 2])
    assert first == second and read("article_list_drafts")["total"] == 1


def test_mcp_opt_in_structure_template_propose_only_and_revoke(call, read, client, library, mcp_url):
    doc = make(call, library, "<p>请确认。</p><p>{{项目}}</p><p><a href='https://example.org'>外链</a></p>")
    template = call("kb_save_template", {**base(doc), "name": "会议"}).json()
    other = call("kb_create_library", {"name": "另一个空间"}).json()["id"]
    restricted = make(call, other)
    hidden = make(call, library, search_enabled=False)
    source = make(call, other, f'<p><a href="/app/knowledge?id={doc["id"]}">隐藏来源</a></p>')
    access = client.post(
        "/api/v1/clients",
        json={
            "name": "SDK",
            "scopes": {"kb:read": ["*"], "kb:structure": [library], "kb:propose": [library]},
        },
    ).json()

    async def exercise():
        async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + access["token"]}) as http:
            async with Client(
                streamable_http_client(mcp_url, http_client=http), mode="auto", cache=None
            ) as sdk:
                tools = {t.name: t for t in (await sdk.list_tools()).tools}
                assert {
                    "kb_read_blocks",
                    "kb_propose_paragraphs",
                    "kb_list_templates",
                    "kb_document_links",
                    "kb_preview_template",
                } <= tools.keys()
                assert not {
                    "kb_publish_draft",
                    "article_read_draft",
                    "kb_save_template",
                    "kb_use_template",
                    "kb_paragraph_inbox",
                }.intersection(tools)
                assert not tools["kb_propose_paragraphs"].annotations.read_only_hint
                for target in (hidden, restricted, source):
                    assert (await sdk.call_tool("kb_read_blocks", {"document_id": target["id"]})).is_error
                reverse = await sdk.call_tool(
                    "kb_document_links", {"document_id": doc["id"], "direction": "incoming"}
                )
                assert not reverse.is_error and not reverse.structured_content["items"]
                templates = (
                    await sdk.call_tool("kb_list_templates", {"library_id": library})
                ).structured_content
                assert templates["items"][0]["id"] == template["id"]
                preview = await sdk.call_tool(
                    "kb_preview_template",
                    {"template_id": template["id"], "template_version": 1, "values": {"项目": "合成验收"}},
                )
                assert "合成验收" in preview.structured_content["text"]
                result = (
                    await sdk.call_tool("kb_read_blocks", {"document_id": doc["id"]})
                ).structured_content
                change = suggestion(doc, result["items"][:1], ["Hello <script>no</script>"])
                args = {**change, "idempotency_key": "sdk-1"}
                for invalid in [
                    suggestion(doc, result["items"][2:], ["no"]),
                    suggestion(doc, result["items"][:1], ["bad\nline"]),
                ]:
                    assert (
                        await sdk.call_tool(
                            "kb_propose_paragraphs", {**invalid, "idempotency_key": str(uuid4())}
                        )
                    ).is_error
                one = await sdk.call_tool("kb_propose_paragraphs", args)
                assert not one.is_error, one.structured_content
                assert (
                    one.structured_content
                    == (await sdk.call_tool("kb_propose_paragraphs", args)).structured_content
                )
                assert not read("article_list_drafts")["items"]
                info = artifact(client, one.structured_content)
                assert info["payload"]["origin"] == "mcp" and not info["run_id"]
                saved = decision(client, info, "paragraphs", library_id=library, selected=[0])
                assert saved.status_code == 200, saved.text
                again = await sdk.call_tool("kb_propose_paragraphs", {**change, "idempotency_key": "sdk-2"})
                changed = call("kb_update_document", {**base(doc), "search_enabled": False}).json()
                assert (await sdk.call_tool("kb_propose_paragraphs", args)).is_error
                assert not (
                    await sdk.call_tool("kb_list_templates", {"library_id": library})
                ).structured_content["items"]
                assert (await sdk.call_tool("kb_read_blocks", {"document_id": doc["id"]})).is_error
                assert changed["lifecycle_version"] > 1
                return again.structured_content

    queued = asyncio.run(exercise())
    client.delete("/api/v1/clients/" + access["id"])
    info = artifact(client, queued)
    assert "失效" in info["conflict"]
    assert decision(client, info, "paragraphs", library_id=library, selected=[0]).status_code == 403
    assert decision(client, info, "reject").status_code == 200
    with transaction() as db:
        draft = db.scalar(select(ArticleDraft))
        assert "&lt;script&gt;" in draft.body and "<script>" not in draft.body
        assert not db.get(Document, doc["id"]).search_enabled
        assert not db.get(AssistantArtifact, info["id"]).payload


@pytest.mark.parametrize("ask_only", [False, True])
def test_one_step_paragraph_request_is_opt_in_and_idempotent(
    call, read, client, monkeypatch, library, ask_only
):
    from test_assistant import connection

    from knowledgecenter import assistant_runtime

    monkeypatch.setattr(assistant_runtime, "launch", lambda *_: None)
    doc = make(call, library)
    chosen = blocks(read, doc)[1]
    model = connection(client)
    value = {
        **base(doc),
        "block_ids": [chosen["block_id"]],
        "ask_only": ask_only,
        "instruction": "请核对这一段",
        "connection_id": model["id"],
    }
    path = "/api/v1/assistant/paragraph-runs"

    def submit(args):
        return client.post(path, json=args, headers={"Idempotency-Key": "one-step"})

    assert submit({**value, "block_ids": [str(uuid4())]}).status_code == 409
    assert submit({**value, "block_ids": [chosen["block_id"]] * 2}).status_code == 422
    row = submit(value)
    assert row.status_code == 200, row.text
    run = row.json()
    assert run["modules"] == ["knowledge"] and run["source_scope"]["block_ids"] == value["block_ids"]
    assert submit(value).json()["id"] == run["id"]
    assert submit({**value, "instruction": "换一条"}).status_code == 409
    names = {t["name"] for t in internal_tools(run["modules"], run["source_scope"])}
    assert ("assistant_propose_paragraphs" in names) is not ask_only and "kb_read_blocks" in names
    assert len(names) == (1 if ask_only else 2)
    with transaction() as db:
        assert db.get(AssistantRun, run["id"]).context_info["use_memory"] is False
    assert tool(run["id"], "kb_read_blocks", {"document_id": doc["id"]})["total"] == 1


def test_identical_restore_keeps_exact_article_and_block_citations(client, call, read, library, monkeypatch):
    from knowledgecenter.assistant_sources import publication_id

    doc = make(call, library, "<p>依据</p>")
    first = read("kb_read_blocks", base(doc))["version_id"]
    run = start(client, monkeypatch)
    full = tool(run["id"], "kb_read_article", {"document_id": doc["id"]})
    block = tool(run["id"], "kb_read_blocks", {"document_id": doc["id"]})["items"][0]
    second = update(call, doc, "<p>第二版</p>")
    third = call("kb_restore_source_version", {**base(second), "version_id": first, "confirmed": True}).json()
    assert doc["content_hash"] == third["content_hash"]
    assert read("kb_read_blocks", base(third))["version_id"] != first
    for item in [full, block]:
        source = client.get("/api/v1/assistant/sources/" + item["source_id"]).json()
        assert source["text"] == "依据" and source["version_id"] == first
        assert source["historical"]
    assert publication_id({"content_hash": doc["content_hash"]}) is None
    assert publication_id({"content_hash": doc["content_hash"], "revision": "one"}) == "parsed:one"
