"""Storage acceptance inside the disposable runtime harness; no live mounts or keys."""

import io
import json
import os
import threading
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from object_fixture import server
from sqlalchemy import text
from starlette.testclient import TestClient

from knowledgecenter import backup_jobs, backup_runner, storage_migrations, vault
from knowledgecenter.app import app
from knowledgecenter.backup_crypto import encrypt
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import StorageMigration
from knowledgecenter.storage_snapshot import export

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
command.upgrade(Config("/app/alembic.ini"), "head")
owner = create_user("storage-probe", "synthetic-storage-probe-password")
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


def advance(job_id, target):
    for _ in range(100):
        storage_migrations.step()
        with transaction() as db:
            job = db.get(StorageMigration, job_id)
            if job.state == target:
                return storage_migrations.public(job)
            assert job.state != "failed", job.error_code
    raise AssertionError("Migration did not reach expected state")


with server(0) as endpoint:
    thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
    thread.start()
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={
                    "username": "storage-probe",
                    "password": "synthetic-storage-probe-password",
                },
            )
            login.raise_for_status()
            client.headers["X-CSRF-Token"] = login.json()["csrf_token"]

            def post(path, body, status=200):
                response = client.post(
                    "/api/v1/" + path, json=body, headers={"Idempotency-Key": str(uuid4())}
                )
                assert response.status_code == status, (path, response.text)
                return response.json()

            library = client.get("/api/v1/query/kb_list_libraries").json()["items"][0]["id"]
            article = post(
                "commands/kb_create_article",
                {"library_id": library, "title": "Synthetic storage probe", "body": "<p>Original</p>"},
            )
            original = client.get(f"/api/v1/documents/{article['id']}/original").content
            connection = post(
                "storage/connections",
                {
                    "name": "Synthetic S3",
                    "provider": "s3",
                    "endpoint": f"http://127.0.0.1:{endpoint.server_port}",
                    "region": "us-east-1",
                    "bucket": "synthetic-bucket",
                    "prefix": "probe",
                    "allow_private": True,
                    "access_key": "synthetic-access",
                    "secret_key": "synthetic-secret",
                },
            )
            post(f"storage/connections/{connection['id']}/test", {"expected_version": connection["version"]})
            for target in [connection["id"], None]:
                binding = client.get("/api/v1/storage").json()["current"]
                job = post(
                    "storage/migrations",
                    {"target_id": target, "expected_version": binding["version"], "confirmed": True},
                )
                post(
                    "commands/kb_create_article",
                    {"library_id": library, "title": "Fenced", "body": "<p>Fenced</p>"},
                    status=409,
                )
                ready = advance(job["id"], "ready")
                post(
                    f"storage/migrations/{job['id']}",
                    {"action": "switch", "expected_version": ready["version"], "confirmed": True},
                )
                advance(job["id"], "completed")
                assert client.get(f"/api/v1/documents/{article['id']}/original").content == original
                if target:
                    snapshot = export("/tmp/object-snapshot")
                    assert snapshot["storage_mode"] == "object" and snapshot["files"] >= 2
            assert client.get("/api/v1/storage").json()["current"]["connection_id"] is None
            # Same real HTTP endpoint, separate backup namespace, restricted roles.
            from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
            from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
            backup_root = Path("/tmp/backups")
            backup_root.mkdir()
            settings().backup_root = backup_root
            synthetic_key = X25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            with (backup_root / "full-20261022T000000Z-1234abcd.kcb").open("wb") as output:
                encrypt(io.BytesIO(b"Synthetic backup payload.\n" * 400000), output, synthetic_key)
            state = client.get("/api/v1/storage").json()["backup"]["current"]
            changed = client.put("/api/v1/storage/backup", headers={"Idempotency-Key": str(uuid4())}, json={
                "mode": "object", "connection_id": connection["id"], "expected_version": state["version"], "confirmed": True,
            })
            assert changed.status_code == 200, changed.text
            requested = post("storage/backup/jobs", {"kind": "sync", "expected_version": changed.json()["version"], "confirmed": True})
            claimed = backup_jobs.claim(scheduled=True)
            assert claimed["id"] == requested["id"]
            copies = backup_runner.publish(claimed["id"])
            assert copies["copied"] == 1
            repeated = backup_runner.publish(claimed["id"])
            assert repeated["verified"] == 1 and repeated["copied"] == 0
            backup_jobs.finish(claimed["id"], {"job_id": claimed["id"], "status": "success", "copy": copies})
            assert client.get("/api/v1/storage").json()["current"]["connection_id"] is None
            with transaction() as db:
                assert not db.scalar(text("SELECT has_schema_privilege(current_user, 'vault', 'USAGE')"))
                assert not db.scalar(text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')"))
        print(
            json.dumps(
                {
                    "restricted_roles": True,
                    "real_http_s3": True,
                    "roundtrip": True,
                    "write_fence": True,
                    "portable_snapshot": snapshot,
                    "cloud_credentials_used": False,
                    "encrypted_backup_multipart": copies,
                    "encrypted_backup_retry": repeated,
                }
            )
        )
    finally:
        endpoint.shutdown()
        thread.join(timeout=3)
