"""Runs only inside verify_assistant_runtime's isolated container/database."""

import asyncio
import base64
import json
import os
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
from alembic import command
from alembic.config import Config
from PIL import Image
from sqlalchemy import select, text

from knowledgecenter import assistant_providers, vault
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import AssistantConnection, TodoList

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
command.upgrade(Config("/app/alembic.ini"), "head")
owner = create_user("assistant-probe", "synthetic-assistant-probe-password")
vault.save_private(
    Path("/tmp/machine.json"),
    {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))},
)
with transaction(vault=True) as db:
    vault.initialize(db, owner, Path("/tmp/recovery.json"))
with transaction() as db:
    for statement in [
        "CREATE ROLE kc_probe_app LOGIN",
        "CREATE ROLE kc_probe_vault LOGIN",
        "GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app,kc_probe_vault",
        "GRANT USAGE ON SCHEMA public TO kc_probe_app,kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app",
        "REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app",
        "GRANT USAGE ON SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_probe_vault",
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
    ]:
        db.execute(text(statement))
settings().database_url = "postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
settings().vault_database_url = "postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
vault_engine().dispose()
vault_engine.cache_clear()


# In-image contract test: all model traffic stays in this synthetic transport.
async def client_for(connection):
    def respond(request):
        body = json.loads(request.content)
        vision = [
            b
            for m in body["messages"]
            if isinstance(m.get("content"), list)
            for b in m["content"]
            if b.get("type") == "image_url"
        ]
        assert len(vision) == 1
        with Image.open(BytesIO(base64.b64decode(vision[0]["image_url"]["url"].split(",", 1)[1]))) as picture:
            picture.verify()
        done = any(m["role"] == "tool" for m in body["messages"])
        output = [
            {
                "id": "synthetic",
                "choices": [{"index": 0, "delta": {"reasoning_content": "合成验证"}, "finish_reason": None}],
            }
        ]
        if done:
            output.append(
                {"choices": [{"index": 0, "delta": {"content": "已核对工具结果"}, "finish_reason": "stop"}]}
            )
        else:
            output.append(
                {
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "synthetic-call",
                                        "function": {
                                            "name": "todo_create_list",
                                            "arguments": '{"name":"Synthetic approved list"}',
                                        },
                                    }
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                }
            )
        output.append(
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 30,
                    "completion_tokens": 10,
                    "prompt_tokens_details": {"cached_tokens": 5},
                },
            }
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join("data: " + json.dumps(e) + "\n\n" for e in output) + "data: [DONE]\n\n",
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


assistant_providers.client_for = client_for


async def main():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as http:

            async def post(path, value, key=None):
                response = await http.post(
                    "/api/v1/" + path, json=value, headers={"Idempotency-Key": key or str(uuid4())}
                )
                assert response.status_code == 200, (path, response.status_code, response.text[:300])
                return response.json()

            auth = await post(
                "auth/login",
                {"username": "assistant-probe", "password": "synthetic-assistant-probe-password"},
            )
            http.headers["X-CSRF-Token"] = auth["csrf_token"]
            connection = await post(
                "assistant/connections",
                {
                    "name": "Synthetic shared",
                    "kind": "model",
                    "protocol": "chat_completions",
                    "endpoint": "https://synthetic.invalid/v1",
                    "model": "synthetic",
                    "enabled": True,
                    "supports_images": True,
                    "api_key": "synthetic-probe-key",
                },
            )
            assert "api_key" not in connection
            raw_image = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
            )
            for allow in (False, True):
                image_id = str(uuid4())
                uploaded = await http.put(
                    "/api/v1/assistant/images/" + image_id,
                    content=raw_image,
                    headers={"content-type": "image/png", "x-file-name": "probe.png"},
                )
                assert uploaded.status_code == 200
                assert (await http.get(uploaded.json()["url"])).headers["content-type"] == "image/png"
                conv = await post("assistant/conversations", {"id": str(uuid4())})
                run = await post(
                    "assistant/runs",
                    {
                        "conversation_id": conv["id"],
                        "connection_id": connection["id"],
                        "prompt": "Synthetic write",
                        "image_ids": [image_id],
                        "modules": ["todos"],
                    },
                )
                stream = await http.get("/api/v1/assistant/runs/" + run["id"] + "/events")
                assert "awaiting_approval" in stream.text
                detail = (await http.get("/api/v1/assistant/runs/" + run["id"])).json()
                call = next(b for b in detail["blocks"] if b["kind"] == "tool")
                result = await post(
                    "assistant/approvals/" + call["id"], {"allow": allow, "fingerprint": call["fingerprint"]}
                )
                stream = await http.get(
                    "/api/v1/assistant/runs/" + run["id"] + "/events", params={"after": result["event_seq"]}
                )
                assert "completed" in stream.text
                final = (await http.get("/api/v1/assistant/runs/" + run["id"])).json()
                assert final["state"] == "completed" and len(final["usage"]) == 2
                assert final["images"][0]["id"] == image_id
                assert final["usage"][0]["cache_read_tokens"] == 5
                assert final["usage"][0]["cache_write_tokens"] is None
            with transaction() as db:
                assert (
                    len(list(db.scalars(select(TodoList).where(TodoList.name == "Synthetic approved list"))))
                    == 1
                )
                assert db.scalar(text("SELECT current_user")) == "kc_probe_app"
                assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
            with transaction(vault=True) as db:
                row = db.get(AssistantConnection, connection["id"])
                assert b"synthetic-probe-key" not in row.ciphertext
                assert db.scalar(text("SELECT current_user")) == "kc_probe_vault"
                assert not db.scalar(text("SELECT has_table_privilege(current_user,'users','SELECT')"))
            totals = (await http.get("/api/v1/assistant/usage")).json()["totals"]
            assert totals["input_tokens"]["value"] == 120
            history = (await http.get("/api/v1/assistant/conversations")).json()["items"]
            assert len(history) == 2
            targets = [{"id": item["id"], "expected_version": item["version"]} for item in history]
            archived = await post("assistant/conversations/batch", {"operation": "archive", "items": targets})
            assert archived["count"] == 2
            history = (await http.get("/api/v1/assistant/conversations?archived=true")).json()["items"]
            restored = await post(
                "assistant/conversations/batch",
                {
                    "operation": "restore",
                    "items": [{"id": history[0]["id"], "expected_version": history[0]["version"]}],
                },
            )
            assert restored["count"] == 1
            history = (await http.get("/api/v1/assistant/conversations")).json()["items"]
            assert len(history) == 1
            await post(
                "assistant/conversations/batch",
                {
                    "operation": "archive",
                    "items": [{"id": history[0]["id"], "expected_version": history[0]["version"]}],
                },
            )
            history = (await http.get("/api/v1/assistant/conversations?archived=true")).json()["items"]
            delete_request = {
                "operation": "delete",
                "confirm_delete": True,
                "items": [{"id": item["id"], "expected_version": item["version"]} for item in history],
            }
            delete_key = str(uuid4())
            removed = await post("assistant/conversations/batch", delete_request, key=delete_key)
            assert removed["count"] == 2
            assert await post("assistant/conversations/batch", delete_request, key=delete_key) == removed
            assert (await http.get("/api/v1/assistant/conversations?archived=true")).json()["items"] == []
            assert (await http.get("/api/v1/assistant/runs/" + run["id"])).status_code == 404
            assert (await http.get("/api/v1/assistant/runs/" + run["id"] + "/events")).status_code == 404
            assert (await http.get(uploaded.json()["url"])).status_code == 404
            assert (await http.get("/api/v1/assistant/usage")).json()["totals"] == totals
            with transaction() as db:
                assert db.scalar(text("SELECT count(*) FROM assistant_images")) == 0
                assert db.scalar(text("SELECT count(*) FROM assistant_events")) == 0
                assert db.scalar(text("SELECT count(*) FROM assistant_tool_calls")) == 0
                assert (
                    db.scalar(
                        text(
                            "SELECT count(*) FROM assistant_runs WHERE prompt <> '' OR context <> '[]'::jsonb OR blocks <> '[]'::jsonb"
                        )
                    )
                    == 0
                )
                assert (
                    db.scalar(
                        text("SELECT count(*) FROM assistant_conversations WHERE deleted_at IS NOT NULL")
                    )
                    == 2
                )
    print(
        json.dumps(
            {
                "limited_public_and_vault_roles": True,
                "encrypted_configuration": True,
                "sse_and_usage": True,
                "deny_blocks_write": True,
                "approve_executes_once": True,
                "synthetic_provider_only": True,
                "private_image_input_and_readback": True,
                "conversation_lifecycle_and_bulk_delete": True,
                "deleted_content_fenced_and_usage_retained": True,
                "schema_revision": "0013",
            }
        )
    )


asyncio.run(main())
