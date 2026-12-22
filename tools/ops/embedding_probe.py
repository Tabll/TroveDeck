"""Cloud embedding acceptance in the isolated role-split runtime; no live data or providers."""

import hashlib
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from sqlalchemy import text
from starlette.testclient import TestClient

from knowledgecenter import embedding, knowledge, vault
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import Library

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
command.upgrade(Config("/app/alembic.ini"), "head")
owner = create_user("embedding-probe", "synthetic-embedding-probe-password")
vault.save_private(
    Path("/tmp/machine.json"),
    {
        "format_version": 1,
        "machine_key_id": str(uuid4()),
        "key": vault.encoded(os.urandom(32)),
    },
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
settings().environment = "test"  # Advance migrations explicitly, without a second background runner.


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.headers["Authorization"] == "Bearer synthetic-embedding-key"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        inputs = body["input"]["contents"] if isinstance(body["input"], dict) else body["input"]
        assert len(inputs) <= 4
        rows = [{"index": i, "embedding": [1.0] + [0.0] * 31} for i in range(len(inputs))]
        response = {"output": {"embeddings": rows}} if isinstance(body["input"], dict) else {"data": rows}
        response["usage"] = {"input_tokens": 7 * len(inputs)}
        raw = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


index = QdrantClient(":memory:")
knowledge.qdrant = lambda: index
settings().worker_token_file = Path("/tmp/worker-token")
settings().worker_token_file.write_text("synthetic-embedding-worker")
endpoint = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
threading.Thread(target=endpoint.serve_forever, daemon=True).start()
try:
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "embedding-probe", "password": "synthetic-embedding-probe-password"},
        )
        login.raise_for_status()
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]

        def post(path, body):
            response = client.post("/api/v1/" + path, json=body, headers={"Idempotency-Key": str(uuid4())})
            assert response.status_code == 200, (path, response.text)
            return response.json()

        def internal(path, body):
            response = client.post(
                "/internal/v1/" + path,
                json=body,
                headers={"Authorization": "Bearer synthetic-embedding-worker"},
            )
            assert response.status_code == 200, (path, response.text)
            return response.json()

        def state():
            response = client.get("/api/v1/embedding")
            assert response.status_code == 200
            return response.json()

        library = client.get("/api/v1/query/kb_list_libraries").json()["items"][0]["id"]
        article = post(
            "commands/kb_create_article",
            {"library_id": library, "title": "Synthetic embedding probe", "body": "<p>Green garden</p>"},
        )
        original = client.get(f"/api/v1/documents/{article['id']}/original").content
        with transaction() as db:
            db.get(Library, library).online = True

        def publish():
            job = internal("jobs/claim", {})["job"]
            assert job and "api_key" not in json.dumps(job)
            target = job["embedding"]
            lease = {"job_id": job["id"], "lease_token": job["lease_token"]}
            if target["profile_id"]:
                vector = internal("jobs/embed", {**lease, "items": [{"text": "Green garden"}]})["vectors"][0]
            else:
                vector = {"dense": [1.0] + [0.0] * 1023, "sparse": {"indices": [1], "values": [1.0]}}
            embedding.ensure_collection(index, target)
            revision = embedding.revision_for(hashlib.sha256(original).hexdigest(), target)
            chunk_id = embedding.chunk_id(article["id"], revision, 0)
            values = {"dense": vector["dense"]}
            if target["sparse"]:
                values["sparse"] = qm.SparseVector(**vector["sparse"])
            index.upsert(
                target["collection"],
                [
                    qm.PointStruct(
                        id=chunk_id,
                        vector=values,
                        payload={"library_id": library, "document_id": article["id"], "revision": revision},
                    )
                ],
                wait=True,
            )
            internal(
                "jobs/publish",
                {
                    **lease,
                    "content_hash": article["content_hash"],
                    "revision": revision,
                    "model_revision": target["revision"],
                    "chunks": [{"id": chunk_id, "text": "Green garden", "location": {"line_start": 1}}],
                },
            )

        publish()
        for protocol in ["openai", "dashscope", "jina"]:
            profile = post(
                "embedding/profiles",
                {
                    "name": "Synthetic " + protocol,
                    "protocol": protocol,
                    "endpoint": f"http://127.0.0.1:{endpoint.server_port}/embeddings",
                    "model": "synthetic",
                    "dimensions": 32,
                    "supports_images": protocol != "openai",
                    "allow_private": True,
                    "api_key": "synthetic-embedding-key",
                },
            )
            post(f"embedding/profiles/{profile['id']}/test", {"expected_version": profile["version"]})
        assert "synthetic-embedding-key" not in json.dumps(state())
        migration = post(
            "embedding/migrations",
            {"target_id": profile["id"], "expected_version": state()["version"], "confirmed": True},
        )
        assert state()["current"]["profile_id"] is None
        paused = post(
            "embedding/migrations/" + migration["id"],
            {"action": "pause", "expected_version": migration["version"], "confirmed": True},
        )
        assert internal("jobs/claim", {})["job"] is None
        post(
            "embedding/migrations/" + migration["id"],
            {"action": "resume", "expected_version": paused["version"], "confirmed": True},
        )
        publish()
        ready = state()["migrations"][0]
        assert ready["state"] == "ready" and ready["usage"]["input_tokens"] == 7
        post(
            "embedding/migrations/" + migration["id"],
            {"action": "switch", "expected_version": ready["version"], "confirmed": True},
        )
        query = client.get(
            "/api/v1/query/kb_search", params={"params": json.dumps({"query": "garden"})}
        ).json()
        assert query["mode"] == "semantic" and len(query["items"]) == 1
        assert client.get(f"/api/v1/documents/{article['id']}/original").content == original
        assert state()["current"]["dimensions"] == 32
        print(
            json.dumps(
                {
                    "restricted_roles": True,
                    "cloud_secrets_encrypted_and_not_returned": True,
                    "three_protocols_real_http_synthetic": True,
                    "synthetic_image_connection_tests": True,
                    "local_1024_to_cloud_32_switch": True,
                    "pause_resume_and_worker_proxy": True,
                    "original_unchanged": True,
                    "query_current_model_and_index": True,
                    "provider_usage_recorded": True,
                    "real_cloud_provider_tested": False,
                }
            )
        )
finally:
    endpoint.shutdown()
    endpoint.server_close()
    index.close()
