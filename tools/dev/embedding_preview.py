"""Isolated embedding preview: synthetic HTTP model, SQL and local Qdrant only."""

import os
import threading
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(".local/embedding-preview")
DATABASE = "kc_embedding_preview_20261022"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
    KB_ENVIRONMENT="development",
    KB_PUBLIC_BASE_URL="http://127.0.0.1:18054",
    KB_DATA_ROOT=str(ROOT),
    KB_SOURCE_ROOT=str(ROOT / "source"),
    KB_BACKUP_ROOT=str(ROOT / "backups"),
    KB_VAULT_MACHINE_KEY_FILE=str(ROOT / "vault-machine.json"),
    KB_WORKER_TOKEN_FILE=str(ROOT / "worker-token"),
    KB_MODEL_URL="http://127.0.0.1:18054/demo",
    KB_SERVICE_URL="http://127.0.0.1:18054",
    KB_SCHEDULER_ENABLED="false",
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from qdrant_client import QdrantClient
    from sqlalchemy import select

    from knowledgecenter import knowledge, vault, worker
    from knowledgecenter.app import app
    from knowledgecenter.cli import create_user
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import User

    if os.environ.get("KC_PREVIEW_PARSER_IMAGE"):
        # A one-shot Linux OCR child for Macs without Tesseract. No network,
        # credentials or live directories are mounted into this child.
        original_popen = worker.subprocess.Popen

        def parser_child(args, **kwargs):
            if len(args) > 3 and args[1:3] == ["-m", "knowledgecenter.parse_task"]:
                source = Path(args[3]).resolve()
                args = [
                    "docker",
                    "run",
                    "--rm",
                    "--platform",
                    "linux/amd64",
                    "--network",
                    "none",
                    "--read-only",
                    "--tmpfs",
                    "/tmp",
                    "--memory",
                    "2g",
                    "--cpus",
                    "2",
                    "--pids-limit",
                    "64",
                    "-v",
                    str(source.parent) + ":/input:ro",
                    os.environ["KC_PREVIEW_PARSER_IMAGE"],
                    "python",
                    "-m",
                    "knowledgecenter.parse_task",
                    "/input/" + source.name,
                    *args[4:],
                ]
            return original_popen(args, **kwargs)

        worker.subprocess.Popen = parser_child

    assert engine().url.database == DATABASE and engine().url.port == 15440
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        present = db.scalar(select(User.id).limit(1))
    if not present:
        user = create_user("embedding-preview", "synthetic-embedding-password")
        vault.save_private(
            ROOT / "vault-machine.json",
            {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))},
        )
        with transaction(vault=True) as db:
            vault.initialize(db, user, ROOT / "recovery.json")
    token_path = ROOT / "worker-token"
    if not token_path.exists():
        token_path.write_text("synthetic-embedding-preview-worker")
        token_path.chmod(0o600)
    index = QdrantClient(path=str(ROOT / "qdrant"), force_disable_check_same_thread=True)
    knowledge.qdrant = lambda: index

    @app.get("/demo/healthz")
    def health():
        return {"status": "ready"}

    @app.post("/demo/embed")
    async def local(request: Request):
        body = await request.json()
        return {
            "revision": "",
            "items": [{"dense": [1.0] + [0.0] * 1023, "sparse": {"1": 1.0}} for _ in body["texts"]],
        }

    @app.post("/demo/embeddings")
    async def cloud(request: Request):
        if request.headers.get("authorization") != "Bearer synthetic-embedding-key":
            return JSONResponse({"error": "synthetic_auth"}, status_code=401)
        body = await request.json()
        if body.get("model") == "synthetic-failure":
            return JSONResponse({"error": "synthetic_rate_limit"}, status_code=429)
        inputs = body["input"]["contents"] if isinstance(body["input"], dict) else body["input"]
        dimension = body.get("dimensions") or body.get("parameters", {}).get("dimension") or 32
        rows = [{"index": i, "embedding": [1.0] + [0.0] * (dimension - 1)} for i in range(len(inputs))]
        result = {"output": {"embeddings": rows}} if isinstance(body["input"], dict) else {"data": rows}
        return {**result, "usage": {"input_tokens": 7 * len(inputs)}}

    def work():
        time.sleep(2)
        while True:
            try:
                worker.scan()
                job = worker.call("jobs/claim", {})["job"]
                if job:
                    worker.process(job, index)
            except Exception as error:
                print("synthetic_worker_wait", type(error).__name__, flush=True)
            time.sleep(2)

    threading.Thread(target=work, daemon=True).start()
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(initialize(), host="127.0.0.1", port=18054, access_log=False)
