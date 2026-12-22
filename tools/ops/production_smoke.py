"""Run inside the existing deployment, using its initial login without exporting any secret.

Only synthetic, explicitly named acceptance resources are created. The saved state contains IDs,
not credentials. The temporary MCP client is restricted to those resources and revoked afterward.
"""

import argparse
import asyncio
import json
import logging
import os
import statistics
import time
from pathlib import Path
from uuid import uuid4

import httpx
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

logging.basicConfig(level=logging.WARNING)
ROOT = Path("/acceptance")
STATE = ROOT / "state.json"
login = json.loads(Path("/bootstrap/login.json").read_text())
base = (os.environ.get("KB_PUBLIC_BASE_URL") or login.get("url", "https://kb.example.com")).removesuffix("/app/").rstrip("/")
client = httpx.Client(base_url=base, timeout=180, headers={"Origin": base})


def checked(response):
    if response.status_code != 200:
        try:
            code = response.json().get("error", {}).get("code", "unknown")
        except Exception:
            code = "non_json"
        raise RuntimeError(f"Acceptance request failed: status={response.status_code} code={code}")
    return response.json()


authenticated = checked(
    client.post("/api/v1/auth/login", json={"username": login["username"], "password": login["password"]})
)
client.headers["X-CSRF-Token"] = authenticated["csrf_token"]


def command(name, data, key=None):
    return checked(
        client.post("/api/v1/commands/" + name, json=data, headers={"Idempotency-Key": key or str(uuid4())})
    )


def query(name, data=None):
    return checked(client.get("/api/v1/query/" + name, params={"params": json.dumps(data or {})}))


def save(state):
    STATE.write_text(json.dumps(state, indent=2))
    STATE.chmod(0o600)


async def mcp_roundtrip(token, state):
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + token}, timeout=120) as transport:
        async with streamable_http_client(base + "/mcp", http_client=transport) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.list_tools()
                names = {tool.name for tool in listing.tools}
                assert "todo_set_status" in names and "kb_search" in names
                assert "secrets_view" not in names and "finance_create_entry" not in names
                changed = await session.call_tool(
                    "todo_set_status",
                    {
                        "item_id": state["todo_id"],
                        "expected_version": 1,
                        "status": "done",
                        "result": "标准 MCP HTTPS 验收完成",
                        "idempotency_key": "acceptance-done-" + state["todo_id"],
                    },
                )
                assert not changed.is_error
                body = changed.structured_content or json.loads(changed.content[0].text)
                assert body["status"] == "done"
                denied = await session.call_tool("todo_list_items", {"list_id": state["other_list_id"]})
                assert (
                    denied.is_error
                    or (denied.structured_content or json.loads(denied.content[0].text))["total"] == 0
                )
                claimed = await session.call_tool(
                    "todo_claim_item",
                    {
                        "item_id": state["running_todo_id"],
                        "expected_version": 1,
                        "idempotency_key": "acceptance-claim-" + state["running_todo_id"],
                    },
                )
                assert not claimed.is_error
                state["mcp_tools"] = len(names)
                state["run"] = claimed.structured_content or json.loads(claimed.content[0].text)
                save(state)


async def mcp_readonly_roundtrip(token, state):
    """A separate SDK connection exercises the same limited token without expanding its grants."""
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + token}, timeout=120) as transport:
        async with streamable_http_client(base + "/mcp", http_client=transport) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                assert {"todo_get_item", "kb_search", "finance_summarize"} <= names
                assert not any(name.startswith("secrets_") for name in names)
                for name, arguments in [
                    ("todo_get_item", {"item_id": state["todo_id"]}),
                    ("finance_summarize", {"book_id": state["book_id"]}),
                    (
                        "kb_search",
                        {"query": "花园晚上几点开放", "library_ids": [state["library_id"]], "top_k": 5},
                    ),
                ]:
                    result = await session.call_tool(name, arguments)
                    assert not result.is_error
                    body = result.structured_content or json.loads(result.content[0].text)
                    if name == "todo_get_item":
                        assert body["id"] == state["todo_id"]
                    elif name == "finance_summarize":
                        assert body["totals"][0]["expense"] == "20.10"
                    else:
                        assert body["mode"] == "hybrid" and not body["degraded"]
                        assert "garden.md" in {item["title"] for item in body["items"]}


async def mcp_clients(token, state):
    await asyncio.gather(mcp_roundtrip(token, state), mcp_readonly_roundtrip(token, state))


def prepare():
    if STATE.exists():
        raise RuntimeError("Acceptance state already exists; do not duplicate writes")
    state = {
        "label": "验收·合成数据 " + str(uuid4())[:8],
        "owner_id": authenticated["user_id"],
        "created_at": time.time(),
    }
    save(state)
    state["library_id"] = command("kb_create_library", {"name": state["label"]})["id"]
    save(state)
    state["list_id"] = command("todo_create_list", {"name": state["label"]})["id"]
    save(state)
    state["other_list_id"] = next(
        item["id"] for item in query("todo_list_lists")["items"] if item["id"] != state["list_id"]
    )
    item = {"list_id": state["list_id"], "title": "合成验收 · 网页与 MCP 共用版本"}
    state["todo_id"] = command("todo_create_item", item, key="acceptance-web-" + state["list_id"])["id"]
    save(state)
    assert (
        command("todo_create_item", item, key="acceptance-web-" + state["list_id"])["id"] == state["todo_id"]
    )
    state["running_todo_id"] = command(
        "todo_create_item",
        {"list_id": state["list_id"], "title": "合成验收 · 恢复租约围栏", "assignee_type": "ai"},
    )["id"]
    save(state)
    state["book_id"] = command("finance_create_book", {"name": state["label"]})["id"]
    save(state)
    first = command(
        "finance_create_account",
        {
            "book_id": state["book_id"],
            "name": "合成现金",
            "opening_balance": "1000.00",
            "opening_date": "2026-10-01",
        },
    )["id"]
    second = command(
        "finance_create_account",
        {"book_id": state["book_id"], "name": "合成银行卡", "opening_date": "2026-10-01"},
    )["id"]
    data = {
        "book_id": state["book_id"],
        "account_id": first,
        "business_date": "2026-10-11",
        "currency": "CNY",
    }
    expense = command(
        "finance_create_entry", {**data, "kind": "expense", "amount": "32.10", "category": "验收餐饮"}
    )
    command(
        "finance_create_entry", {**data, "kind": "refund", "amount": "12.10", "original_id": expense["id"]}
    )
    command(
        "finance_create_entry",
        {**data, "kind": "transfer", "amount": "100.00", "counter_account_id": second, "fee": "0.10"},
    )
    assert query("finance_summarize", {"book_id": state["book_id"]})["totals"][0]["expense"] == "20.10"
    finish_prepare(state)


def finish_prepare(state):
    balances = {
        row["name"]: row["balance"]
        for row in query("finance_list_accounts")["items"]
        if row["book_id"] == state["book_id"]
    }
    assert balances == {"合成现金": "879.90", "合成银行卡": "100.00"}
    state["balances"] = balances
    secret = command(
        "secrets_create",
        {
            "name": state["label"],
            "category": "合成验收",
            "username": "not-a-real-account",
            "password": "SYNTHETIC_ONLY_NO_ACCOUNT_20261012",
        },
        key="acceptance-secret-" + state["library_id"],
    )
    state["secret_id"] = secret["id"]
    save(state)
    assert (
        query("secrets_view", {"secret_id": secret["id"]})["password"] == "SYNTHETIC_ONLY_NO_ACCOUNT_20261012"
    )
    assert "SYNTHETIC_ONLY_NO_ACCOUNT" not in json.dumps(query("secrets_find_entries"))
    state["documents"] = {}
    save(state)
    for path in sorted((ROOT / "corpus").iterdir()):
        if path.name.startswith(".") or not path.is_file():
            continue
        with path.open("rb") as stream:
            result = checked(
                client.post(
                    "/api/v1/libraries/" + state["library_id"] + "/upload",
                    files={"file": (path.name, stream)},
                    headers={"Idempotency-Key": "acceptance-upload-" + state["library_id"] + "-" + path.name},
                )
            )
        state["documents"][path.name] = result["id"]
        save(state)
    print(
        json.dumps(
            {
                "phase": "prepared",
                "documents": len(state["documents"]),
                "ledger_exact": True,
                "vault_roundtrip": True,
            }
        ),
        flush=True,
    )


def verify_mcp():
    state = json.loads(STATE.read_text())
    if state.get("client_id"):
        # An interrupted test may have changed tasks. Revoke first and inspect before another run.
        checked(client.delete("/api/v1/clients/" + state["client_id"]))
        state["client_revoked_at"] = state.get("client_revoked_at") or time.time()
        save(state)
        report_path = ROOT / "mcp-verification.json"
        if report_path.exists():
            print(report_path.read_text(), flush=True)
            return
        raise RuntimeError("Previous MCP attempt revoked; inspect task/run state before retrying")
    scopes = {
        "todo:read": [state["list_id"]],
        "todo:write": [state["list_id"]],
        "todo:execute": [state["list_id"]],
        "kb:read": [state["library_id"]],
        "finance:read": [state["book_id"]],
    }
    access = checked(
        client.post(
            "/api/v1/clients", json={"name": state["label"] + " MCP", "scopes": scopes, "expires_days": 1}
        )
    )
    state["client_id"] = access["id"]
    save(state)
    try:
        asyncio.run(mcp_clients(access["token"], state))
        assert query("todo_get_item", {"item_id": state["todo_id"]})["status"] == "done"
    finally:
        # The user authorized this token only for this test. Revoke even when an assertion fails.
        checked(client.delete("/api/v1/clients/" + access["id"]))
        state["client_revoked_at"] = time.time()
        save(state)
    revoked = httpx.post(
        base + "/mcp",
        headers={
            "Authorization": "Bearer " + access["token"],
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        timeout=30,
    )
    assert revoked.status_code == 401
    report = {
        "standard_mcp": True,
        "independent_sdk_connections": 2,
        "knowledge_and_ledger_reads": True,
        "scope_filtered": True,
        "web_readback": True,
        "client_revoked": True,
        "revoked_token_rejected": True,
        "checked_at": time.time(),
    }
    (ROOT / "mcp-verification.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)


def retry_failed_documents():
    state = json.loads(STATE.read_text())
    expected = set(state["documents"].values())
    retried = []
    for item in query("kb_list_documents", {"library_id": state["library_id"]})["items"]:
        if item["id"] in expected and item["status"] == "failed":
            command("kb_retry_document", {"document_id": item["id"]}, key="pdf-fix-retry-" + item["id"])
            retried.append(item["title"])
    print(json.dumps({"retried": retried}, ensure_ascii=False), flush=True)


def adopt_web_todo():
    state = json.loads(STATE.read_text())
    if state.get("client_id"):
        raise RuntimeError("MCP verification already started; do not replace its target")
    title = "合成验收 · 网页创建与 MCP 同步"
    items = query("todo_list_items", {"list_id": state["list_id"], "query": title})["items"]
    matches = [item for item in items if item["title"] == title]
    assert len(matches) == 1, "Create exactly one matching item through the browser first"
    item = matches[0]
    assert item["version"] == 1 and item["status"] == "todo" and item["assignee_type"] == "human"
    state.setdefault("api_created_todo_id", state["todo_id"])
    state["todo_id"] = item["id"]
    state["todo_created_through"] = "browser"
    save(state)
    print(json.dumps({"browser_item_bound": True, "version": 1}), flush=True)


def verify():
    state = json.loads(STATE.read_text())
    assert len(state.get("documents", {})) == 10, "Finish all synthetic uploads first"
    start = time.monotonic()
    while time.monotonic() - start < 900:
        documents = query("kb_list_documents", {"library_id": state["library_id"]})["items"]
        statuses = {doc["title"]: doc["status"] for doc in documents}
        if all(status == "ready" for status in statuses.values()) and len(statuses) == len(
            state["documents"]
        ):
            break
        print(json.dumps({"phase": "indexing", "states": statuses}), flush=True)
        if any(status in {"failed", "quarantined"} for status in statuses.values()):
            raise RuntimeError("Document import needs repair")
        time.sleep(15)
    else:
        raise RuntimeError("Document indexing deadline exceeded")
    questions = [
        ("花园晚上几点开放", "garden.md"),
        ("出发乘坐高铁的时间", "travel.txt"),
        ("在哪里借到显微镜", "guide.html"),
        ("徒步需要带多少饮用水", "hiking.docx"),
        ("读书会交流什么主题", "reading.pptx"),
        ("雨水泵何时检修", "maintenance.xlsx"),
        ("急救包放在哪里", "supplies.csv"),
        ("访客停车免费多长时间", "parking.pdf"),
    ]
    measured = []
    for question, expected in questions:
        tick = time.monotonic()
        result = query("kb_search", {"query": question, "library_ids": [state["library_id"]], "top_k": 5})
        elapsed = time.monotonic() - tick
        assert result["mode"] == "hybrid" and not result["degraded"]
        titles = [row["title"] for row in result["items"]]
        measured.append(
            {
                "question": question,
                "expected": expected,
                "hit": expected in titles,
                "seconds": round(elapsed, 3),
            }
        )
    assert all(row["hit"] for row in measured), "Synthetic retrieval evaluation failed"
    for filename in ["parking.png", "parking-scan.pdf"]:
        text = "".join(
            row["text"]
            for row in query("kb_read_document", {"document_id": state["documents"][filename]})["items"]
        )
        assert "停车" in text and ("两小时" in text or "两小" in text)
    for filename, document_id in state["documents"].items():
        response = client.get("/api/v1/documents/" + document_id + "/original")
        assert response.status_code == 200 and response.content == (ROOT / "corpus" / filename).read_bytes()
    assert (
        query("secrets_view", {"secret_id": state["secret_id"]})["password"]
        == "SYNTHETIC_ONLY_NO_ACCOUNT_20261012"
    )
    report = {
        "phase": "verified",
        "documents": len(state["documents"]),
        "formats": list(state["documents"]),
        "retrieval": measured,
        "recall_at_5": sum(row["hit"] for row in measured) / len(measured),
        "median_query_seconds": round(statistics.median(row["seconds"] for row in measured), 3),
        "max_query_seconds": max(row["seconds"] for row in measured),
        "ocr_chinese": True,
        "originals_identical": True,
        "checked_at": time.time(),
    }
    (ROOT / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["prepare", "verify", "mcp", "resume", "retry", "adopt-web-todo"])
    args = parser.parse_args()
    {
        "prepare": prepare,
        "verify": verify,
        "mcp": verify_mcp,
        "retry": retry_failed_documents,
        "adopt-web-todo": adopt_web_todo,
        "resume": lambda: finish_prepare(json.loads(STATE.read_text())),
    }[args.phase]()
