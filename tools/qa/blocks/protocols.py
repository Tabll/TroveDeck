"""Exercise real loopback HTTP and MCP with three synthetic model streams; no remote accounts."""

import asyncio
import time
from uuid import uuid4

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from .preview import BASE, ROOT


def query(owner, name, params):
    response = owner.post("query/" + name, json=params)
    response.raise_for_status()
    return response.json()


def change(owner, path, payload, key=None):
    response = owner.post(path, json=payload, headers={"Idempotency-Key": key or str(uuid4())})
    response.raise_for_status()
    return response.json()


def get(owner, path):
    response = owner.get(path)
    response.raise_for_status()
    return response.json()


def decide(owner, artifact, **decision):
    return change(
        owner,
        f"assistant/artifacts/{artifact['id']}/decision",
        {
            "expected_version": artifact["version"],
            "fingerprint": artifact["fingerprint"],
            **decision,
        },
    )


def verify_stream(owner, model, baseline, items, ask):
    ids = [row["block_id"] for row in items]
    request = {
        **baseline,
        "block_ids": ids,
        "instruction": "确认所选内容" if ask else "逐段校对",
        "ask_only": ask,
        "connection_id": model["id"],
    }
    key = str(uuid4())
    run = change(owner, "assistant/paragraph-runs", request, key)
    assert change(owner, "assistant/paragraph-runs", request, key)["id"] == run["id"]
    until = time.monotonic() + 40
    while run["state"] in ("queued", "running") and time.monotonic() < until:
        time.sleep(0.25)
        run = get(owner, "assistant/runs/" + run["id"])
    assert run["state"] == "completed", (model["protocol"], run["state"], run.get("error_code"))
    assert run["external_ids"] == [] and run["modules"] == ["knowledge"]
    assert {source["block_id"] for source in run["sources"]} == set(ids)
    assert all(source["available"] and source["version_id"] for source in run["sources"])
    texts = "".join(block["text"] for block in run["blocks"] if block["kind"] == "text")
    assert any("[[source:" + ref["id"] + "]]" in texts for ref in run["sources"])
    if ask:
        assert not run["artifacts"] and "合成回答仅核对选段" in texts
    else:
        assert len(run["artifacts"]) == 1
        artifact = get(owner, "assistant/artifacts/" + run["artifacts"][0]["id"])
        edits = artifact["payload"]["changes"]
        assert [item["block_id"] for item in edits] == ids
        assert {item["source_id"] for item in edits} == {s["id"] for s in run["sources"]}
        assert all(item["replacement"].startswith("合成建议") for item in edits)
        assert decide(owner, artifact, operation="reject")["state"] == "rejected"
    print("PASS", model["protocol"], "ask" if ask else "propose", "scoped citations, retry and review")


async def verify_client(owner, user, library, baseline, items):
    scopes = {name: [library] for name in ("kb:read", "kb:structure", "kb:propose")}
    access = change(owner, "clients", {"name": "Synthetic blocks QA", "scopes": scopes})
    try:
        async with httpx2.AsyncClient(
            headers={"Authorization": "Bearer " + access["token"]}, timeout=30, trust_env=False
        ) as http:
            async with Client(
                streamable_http_client(BASE + "/mcp", http_client=http), mode="auto", cache=None
            ) as sdk:
                tools = {t.name for t in (await sdk.list_tools()).tools}
                assert {
                    "kb_read_blocks",
                    "kb_document_links",
                    "kb_list_templates",
                    "kb_preview_template",
                    "kb_propose_paragraphs",
                } <= tools
                assert (
                    not {"kb_use_template", "article_save_draft", "article_read_draft", "kb_publish_draft"}
                    & tools
                )
                result = (await sdk.call_tool("kb_read_blocks", baseline)).structured_content
                assert result["items"][1:3] == items
                links = await sdk.call_tool(
                    "kb_document_links",
                    {
                        "direction": "incoming",
                        "document_id": baseline["document_id"],
                        "block_id": items[0]["block_id"],
                    },
                )
                # Reading-only template copies and unrelated libraries must not appear.
                assert {item["title"] for item in links.structured_content["items"]} == {"售后操作指南"}
                catalog = (
                    await sdk.call_tool("kb_list_templates", {"library_id": library})
                ).structured_content
                tpl = next(item for item in catalog["items"] if item["name"] == "项目简报")
                preview = await sdk.call_tool(
                    "kb_preview_template",
                    {
                        "template_id": tpl["id"],
                        "template_version": tpl["version"],
                        "values": {"项目": "沿海", "负责人": "Mira"},
                    },
                )
                assert "Mira" in preview.structured_content["text"]
                args = {
                    **baseline,
                    "idempotency_key": str(uuid4()),
                    "changes": [
                        {
                            "block_id": item["block_id"],
                            "text_hash": item["text_hash"],
                            "replacement": "复核 " + item["text"],
                            "reason": "合成建议",
                        }
                        for item in items
                    ],
                }
                proposal = (await sdk.call_tool("kb_propose_paragraphs", args)).structured_content
                assert (await sdk.call_tool("kb_propose_paragraphs", args)).structured_content == proposal
                inbox = query(owner, "kb_paragraph_inbox", {"document_id": baseline["document_id"]})
                assert any(
                    p["id"] == proposal["artifact_id"] and p["origin"] == "mcp" for p in inbox["items"]
                )
                info = get(owner, "assistant/artifacts/" + proposal["artifact_id"])
                result = decide(
                    owner, info, operation="paragraphs", selected=[1], library_id=library, confirmed=True
                )
                identity = {"draft_id": result["receipt"]["draft_id"], "account_id": user}
                draft = query(owner, "article_read_draft", identity)
                assert draft["body"].count("复核 ") == 1 and "复核 " + items[1]["text"] in draft["body"]
                assert query(owner, "kb_read_blocks", baseline)["items"][1:3] == items
                change(
                    owner,
                    "commands/article_discard_draft",
                    {**identity, "expected_version": draft["version"], "library_id": library},
                )
                print(
                    "PASS SDK proposal -> owner review -> one private draft, template preview and backlinks"
                )
    finally:
        owner.delete("clients/" + access["id"]).raise_for_status()


def main():
    if not __debug__ or ROOT.resolve() != ROOT.absolute() or not (ROOT / "workspace-seeded").is_file():
        raise SystemExit("Requires the dedicated seeded preview and Python assertions")
    with httpx.Client(base_url=BASE + "/api/v1/", trust_env=False, timeout=35) as owner:
        session = change(
            owner,
            "auth/login",
            {
                "username": "assistant-preview",
                "password": "synthetic-assistant-password",
            },
        )
        owner.headers["X-CSRF-Token"] = session["csrf_token"]
        try:
            user = get(owner, "auth/me")["user_id"]
            targets = query(owner, "kb_list_documents", {"query": "季度回顾 · 改进计划"})["items"]
            assert len(targets) == 1
            doc = targets[0]
            baseline = {
                "document_id": doc["id"],
                "expected_hash": doc["content_hash"],
                "expected_version": doc["lifecycle_version"],
            }
            items = query(owner, "kb_read_blocks", baseline)["items"][1:3]
            assert len(items) == 2 and all(item["editable"] for item in items)
            models = [row for row in get(owner, "assistant/connections")["items"] if row["kind"] == "model"]
            assert {m["name"] for m in models} == {
                "Synthetic · Chat",
                "Synthetic · Claude",
                "Synthetic · Responses",
            }
            for model in models:
                verify_stream(owner, model, baseline, items[:1], True)
                verify_stream(owner, model, baseline, items, False)
            asyncio.run(verify_client(owner, user, doc["library_id"], baseline, items))
        finally:
            owner.post("auth/logout").raise_for_status()


if __name__ == "__main__":
    main()
