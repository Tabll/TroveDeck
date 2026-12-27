"""Opt in to a real local shadow rebuild on a fresh synthetic legacy preview."""

from contextlib import closing
from uuid import uuid4

import httpx

from tools.qa.retrieval.check_mcp import query
from tools.qa.retrieval.mobile import BASE, SEED, UPGRADE, USERS, configure


def verify(owner, index, worker):
    def process(count):
        for _ in range(count):
            job = worker.call("jobs/claim", {})["job"]
            assert job is not None
            worker.process(job, index)

    def binding():
        return owner.get("/api/v1/embedding").raise_for_status().json()

    def migrate(state, action=None):
        path = "/api/v1/embedding/migrations"
        data = {"confirmed": True, "expected_version": state["version"]}
        if action:
            path += "/" + state["id"]
            data["action"] = action
        return (
            owner.post(path, json=data, headers={"Idempotency-Key": str(uuid4())}).raise_for_status().json()
        )

    def hit():
        result = query(owner, "kb_search", {"query": "CL-042", "filters": {"labels": ["售后"]}})
        assert result["mode"] == "hybrid" and not result["degraded"]
        return next(row for row in result["items"] if "CL-042" in row["text"])

    initial = binding()
    source = initial["current"]
    assert source["collection"] == "synthetic_upgrade_retrieval"
    assert "chunk_version" not in source and not initial["migrations"]
    assert not index.collection_exists(source["collection"])
    process(11)
    assert not worker.call("jobs/claim", {})["job"]
    old = hit()
    print("PASS initial import with legacy binding", flush=True)
    # Two reading-only pages have no points in either collection.
    job = migrate(initial)
    assert job["total"] == 9 and job["destination"]["chunk_version"] == "kc-structure-2"
    process(1)
    paused = migrate(job, "pause")
    assert paused["state"] == "paused" and not worker.call("jobs/claim", {})["job"]
    assert hit()["revision"] == old["revision"]
    assert migrate(paused, "cancel")["state"] == "cancelled"
    assert binding()["current"] == source
    print("PASS pause, read while paused and cancel", flush=True)

    job = migrate(binding())
    assert job["destination"]["collection"] != paused["destination"]["collection"]
    job = migrate(migrate(job, "pause"), "resume")
    assert job["state"] == "running"
    process(9)
    ready = binding()["migrations"][0]
    assert ready["id"] == job["id"] and ready["state"] == "ready" and ready["completed"] == 9
    assert hit()["chunk_id"] == old["chunk_id"]
    migrate(ready, "switch")
    assert binding()["current"] == ready["destination"]
    new = hit()
    assert new["source_hash"] == old["source_hash"] and new["revision"] != old["revision"]
    assert new["location"]["heading_path"] == ["退款"] and "五个工作日" in new["text"]
    ref = {k: old[k] for k in ("document_id", "revision", "chunk_id")}
    replay = query(owner, "kb_read_chunk", ref)["items"][0]
    assert replay["historical"] and not replay["is_active_revision"]
    assert replay["freshness"] == "current" and replay["text"] == old["text"]
    assert index.collection_exists(source["collection"])
    print("PASS resume, shadow build, switch and old evidence replay")


def main():
    if not __debug__ or not UPGRADE or not SEED.is_file():
        raise SystemExit("Start a fresh KC_RETRIEVAL_UPGRADE=1 preview first and do not use -O")
    configure()
    from knowledgecenter import worker

    with httpx.Client(base_url=BASE, trust_env=False, timeout=60) as owner, closing(worker.qdrant()) as index:
        login = owner.post(
            "/api/v1/auth/login",
            json={"username": USERS[0], "password": "synthetic-assistant-password"},
        ).raise_for_status()
        owner.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        try:
            verify(owner, index, worker)
        finally:
            owner.post("/api/v1/auth/logout").raise_for_status()


if __name__ == "__main__":
    main()
