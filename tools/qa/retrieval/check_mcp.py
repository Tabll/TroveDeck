"""Compare the scoped SDK with REST on the explicitly prepared local retrieval fixture."""

import argparse
import asyncio
from time import perf_counter

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from tools.qa.retrieval.mobile import BASE, READY, UPGRADE


async def paired_queries(invoke, owner, library):
    """Two warm loopback clients, one outstanding request per client. No latency assertion."""
    times = {"REST": [], "MCP": []}

    async def timed(name, call):
        started = perf_counter()
        value = await call
        times[name].append((perf_counter() - started) * 1000)
        assert value["mode"] == "hybrid" and not value["degraded"]
        assert all(hit["library_id"] == library for hit in value["items"] + value["title_matches"])
        return value["items"][0]["chunk_id"]

    for term in ["CL-042", "退回原卡要多久", "余额退款", "异地退货政策", "售后流程"] * 4:
        payload = {"query": term, "top_k": 6}
        rest = asyncio.to_thread(query, owner, "kb_search", {**payload, "library_ids": [library]})
        a, b = await asyncio.gather(timed("REST", rest), timed("MCP", invoke("kb_search", payload)))
        assert a == b
    for name, values in times.items():
        ordered = sorted(values)
        print(f"PASS {name} n=20 warm queries, p50 {ordered[9]:.1f} ms, p95 {ordered[18]:.1f} ms")


async def verify(sdk, owner, library, offline, paired):
    async def invoke(name, params):
        answer = await sdk.call_tool(name, params)
        assert not answer.is_error
        return answer.structured_content

    assert {t.name for t in (await sdk.list_tools()).tools} == {
        "kb_list_libraries",
        "kb_status",
        "kb_read_document",
        "kb_search",
        "kb_read_chunk",
    }
    assert [item["id"] for item in (await invoke("kb_list_libraries", {}))["items"]] == [library]
    payload = {"query": "CL-042", "filters": {"labels": ["售后"]}, "top_k": 6}
    rest = query(owner, "kb_search", {**payload, "library_ids": [library]})
    results = await invoke("kb_search", payload)
    for value in [rest, results]:
        if offline:
            assert value["mode"] == "text-only" and value["degraded"] and value["notice"]
        else:
            assert value["mode"] == "hybrid" and not value["degraded"]
    hit = results["items"][0]
    assert hit["chunk_id"] == rest["items"][0]["chunk_id"] and hit["library_id"] == library
    assert hit["location"]["chunk_position"] > 30 and "CL-042" in hit["text"]
    address = {k: hit[k] for k in ("document_id", "revision", "chunk_id")}
    context = await invoke("kb_read_chunk", {**address, "neighbors": 1})
    assert [row["text"] for row in context["items"]] == ["核对前文。", hit["text"], "核对后文。"]
    assert all(row["revision"] == hit["revision"] for row in context["items"])
    first = await invoke("kb_read_document", {"document_id": hit["document_id"], "revision": hit["revision"]})
    assert hit["chunk_id"] not in [row["chunk_id"] for row in first["items"]]
    assert first["next_cursor"] is not None
    more = await invoke(
        "kb_read_document",
        {
            "document_id": hit["document_id"],
            "revision": hit["revision"],
            "cursor": first["next_cursor"],
        },
    )
    assert hit["chunk_id"] in [row["chunk_id"] for row in more["items"]]
    assert (await sdk.call_tool("kb_read_chunk", {**address, "revision": "wrong"})).is_error
    blocked = await invoke("kb_search", {"query": "机位素材记录", "intent": "exact"})
    assert not blocked["items"] and not blocked["title_matches"]
    assert not blocked["degraded"] and not blocked["notice"]
    old = await invoke("kb_search", {"query": "七个自然日", "intent": "exact"})
    assert old["items"][0]["freshness"] == "stale" and old["coverage"]["stale"] == 1
    print(
        "PASS REST/MCP", results["mode"], "scopes, first hit, pagination, neighbors, versions and exclusions"
    )
    if paired:
        await paired_queries(invoke, owner, library)


def query(owner, name, params):
    response = owner.post("/api/v1/query/" + name, json=params)
    response.raise_for_status()
    return response.json()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Expect explicit text-only fallback")
    mode.add_argument("--paired", action="store_true", help="Also exercise two warm concurrent clients")
    args = parser.parse_args()
    if UPGRADE or not READY.is_file() or not __debug__:
        raise SystemExit("Run mobile.py serve and prepare first, without Python optimization")
    with httpx.Client(base_url=BASE, trust_env=False, timeout=30) as owner:
        login = owner.post(
            "/api/v1/auth/login",
            json={
                "username": "assistant-preview",
                "password": "synthetic-assistant-password",
            },
        )
        login.raise_for_status()
        owner.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        try:
            hits = query(owner, "kb_search", {"query": "CL-042", "intent": "exact"})["items"]
            assert len({item["library_id"] for item in hits}) == 2
            library = next(item["library_id"] for item in hits if item["title"] == "收件与退款进度")
            created = owner.post(
                "/api/v1/clients",
                json={
                    "name": "Synthetic retrieval QA",
                    "scopes": {"kb:read": [library]},
                    "expires_days": 1,
                },
            )
            created.raise_for_status()
            access = created.json()
            try:
                async with httpx2.AsyncClient(
                    headers={"Authorization": "Bearer " + access["token"]},
                    trust_env=False,
                    timeout=30,
                ) as http:
                    async with Client(
                        streamable_http_client(BASE + "/mcp", http_client=http), mode="auto", cache=None
                    ) as sdk:
                        await verify(sdk, owner, library, args.offline, args.paired)
            finally:
                owner.delete("/api/v1/clients/" + access["id"]).raise_for_status()
        finally:
            owner.post("/api/v1/auth/logout").raise_for_status()


if __name__ == "__main__":
    asyncio.run(main())
