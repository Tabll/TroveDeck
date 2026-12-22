"""Backup location independence, host fencing, multipart integrity and failure recovery."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_object_storage import cloud as cloud_fixture
from test_object_storage import configuration, connect, post

from knowledgecenter import backup_jobs, backup_runner
from knowledgecenter.backup_objects import publish_file
from knowledgecenter.common import Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import BackupDestination, BackupJob, StorageBinding, User
from knowledgecenter.storage_config import connection_store


@pytest.fixture(name="cloud")
def backup_cloud(monkeypatch):
    return cloud_fixture.__wrapped__(monkeypatch)


def configure(client, connection=None, mode="object", **extra):
    current = client.get("/api/v1/storage").json()["backup"]["current"]
    return post(
        client,
        "backup",
        {
            "mode": mode,
            "connection_id": connection,
            "expected_version": current["version"],
            "confirmed": True,
        },
        method="PUT",
        **extra,
    )


def request_job(client, kind="full", **extra):
    current = client.get("/api/v1/storage").json()["backup"]["current"]
    return post(
        client,
        "backup/jobs",
        {"kind": kind, "expected_version": current["version"], "confirmed": True},
        **extra,
    )


def checkpoint(tmp_path, size=256):
    path = tmp_path / "full-20261022T000000Z-1234abcd.kcb"
    with path.open("wb") as stream:
        stream.write(b"KCB1")
        # Generated in fixed blocks; the upload itself must not load the file at once.
        chunk = b"synthetic-ciphertext\n" * 1024
        left = size - 4
        while left:
            raw = chunk[:left]
            stream.write(raw)
            left -= len(raw)
    return path


@pytest.mark.parametrize("provider", ["s3", "oss"])
def test_large_backup_multipart_retry_readback_and_separate_originals(
    client, user, cloud, tmp_path, monkeypatch, provider
):
    conn = connect(client, provider)
    target = configure(client, conn["id"])
    assert target["mode"] == "object"
    with transaction() as db:
        assert db.get(StorageBinding, "originals").connection_id is None
    path = checkpoint(tmp_path, 51 * 1024**2)
    monkeypatch.setattr(settings(), "backup_root", tmp_path)
    queued = request_job(client, "sync", key="synthetic-sync")
    assert request_job(client, "sync", key="synthetic-sync")["id"] == queued["id"]
    job = backup_jobs.claim(scheduled=True)
    assert job["id"] == queued["id"] and job["state"] == "running"
    result = backup_runner.publish(job["id"])
    assert result["copied"] == 1 and result["bytes"] == path.stat().st_size
    again = backup_runner.publish(job["id"])
    assert again["copied"] == 0 and again["verified"] == 1
    assert len([r for r in cloud[2] if "partNumber" in r.url.params and len(r.content) > 1024]) == 7
    published = cloud[0]["synthetic-only/" + target["namespace"] + "/" + path.name]
    with path.open("rb") as stream:
        assert hashlib.sha256(published).hexdigest() == hashlib.file_digest(stream, "sha256").hexdigest()
    backup_jobs.finish(job["id"], {"job_id": job["id"], "status": "success", "copy": result})
    final = client.get("/api/v1/storage").json()
    assert final["backup"]["jobs"][0]["state"] == "success"
    assert "synthetic-secret" not in json.dumps(final)
    assert "synthetic-access" not in json.dumps(final)


@pytest.mark.parametrize("fault", ["complete_error", "complete_disconnect", "corrupt_put"])
def test_failed_or_unknown_completion_keeps_local_and_explicit_retry_verifies(
    client, user, cloud, tmp_path, fault
):
    conn = connect(client)
    store = connection_store(conn["id"], "checkpoints/synthetic")
    path = checkpoint(tmp_path)
    cloud[1][fault] = True
    with pytest.raises(Problem):
        publish_file(store, path)
    assert path.exists()
    assert any(r.method == "DELETE" and "uploadId" in r.url.params for r in cloud[2])
    cloud[1][fault] = False
    if fault == "corrupt_put":
        with pytest.raises(Problem, match="目标已有不同内容"):
            publish_file(store, path)
    else:
        assert publish_file(store, path)["copied"] == (fault != "complete_disconnect")


def test_backup_permissions_confirmation_versions_and_connection_guards(client, user, cloud, monkeypatch):
    conn = post(client, "connections", configuration())
    configure(client, conn["id"], status=409)  # Untested target cannot become active.
    conn = post(client, f"connections/{conn['id']}/test", {"expected_version": 1})
    target = configure(client, conn["id"])
    post(client, "backup", {"mode": "local", "expected_version": target["version"]}, method="PUT", status=422)
    post(
        client,
        "backup",
        {"mode": "local", "expected_version": 1, "confirmed": True},
        method="PUT",
        status=409,
    )
    changed = {**configuration(), "expected_version": 1, "bucket": "different-bucket"}
    post(client, "connections/" + conn["id"], changed, method="PUT", status=409)
    job = request_job(client)
    configure(client, None, mode="local", status=409)
    post(
        client,
        "connections/" + conn["id"],
        {**configuration(), "expected_version": 1},
        method="PUT",
        status=409,
    )
    request_job(client, status=409)
    cancelled = post(client, f"backup/jobs/{job['id']}/cancel", {"expected_version": job["version"]})
    assert cancelled["state"] == "cancelled"
    configure(client, None, mode="local")
    configure(client, None, mode="nas", status=409)
    monkeypatch.setattr(settings(), "nas_backup_configured", True)
    assert configure(client, None, mode="nas")["mode"] == "nas"
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.get("/api/v1/storage").status_code == 403
    post(client, "backup/jobs", {"kind": "full", "expected_version": 4, "confirmed": True}, status=403)


def test_two_admin_requests_one_winner_and_host_does_not_replay_interrupted(client, user):
    state = client.get("/api/v1/storage").json()["backup"]["current"]
    body = {"kind": "full", "expected_version": state["version"], "confirmed": True}

    def submit(_):
        return client.post(
            "/api/v1/storage/backup/jobs", json=body, headers={"Idempotency-Key": str(uuid4())}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [200, 409]
    job = backup_jobs.claim(scheduled=True)
    post(client, f"backup/jobs/{job['id']}/cancel", {"expected_version": job["version"]}, status=409)
    assert backup_jobs.claim(scheduled=True) is None
    with transaction() as db:
        assert db.get(BackupJob, job["id"]).state == "interrupted"
        assert len(list(db.scalars(select(BackupJob)))) == 1
    assert backup_jobs.claim(full=True)["id"] != job["id"]


def test_invalid_file_and_existing_collision_are_never_overwritten(client, user, cloud, tmp_path):
    conn = connect(client)
    store = connection_store(conn["id"], "checkpoints/synthetic")
    path = checkpoint(tmp_path)
    cloud[0][store.prefix + path.name] = b"different"
    with pytest.raises(Problem):
        publish_file(store, path)
    assert cloud[0][store.prefix + path.name] == b"different"
    path.unlink()
    path.symlink_to(tmp_path / "absent")
    with pytest.raises(OSError):
        publish_file(store, path)
    path.unlink()
    path.write_bytes(b"plaintext-secret")
    with pytest.raises(Problem) as error:
        publish_file(store, path)
    assert error.value.code == "backup_invalid_file"


def test_restore_fences_backup_target_and_old_requests(client, user, cloud, monkeypatch):
    from knowledgecenter.db import engine
    from knowledgecenter.restore import fence_restored_work

    conn = connect(client)
    before = configure(client, conn["id"])
    job = request_job(client)
    monkeypatch.setattr(settings(), "environment", "restore")
    monkeypatch.setattr(engine(), "url", engine().url.set(database="kc_restore_synthetic"))
    fence_restored_work()
    with transaction() as db:
        target = db.get(BackupDestination, "checkpoints")
        assert target.mode == "local" and target.connection_id is None
        assert target.namespace != before["namespace"]
        assert db.get(BackupJob, job["id"]).state == "cancelled"
    with pytest.raises(Problem):
        backup_jobs.claim(full=True)
    with pytest.raises(Problem):
        backup_runner.publish(job["id"])


def test_automatic_backup_only_copies_new_package_and_never_prunes_unverified_history(
    client, user, cloud, tmp_path, monkeypatch
):
    conn = connect(client)
    destination = configure(client, conn["id"])
    monkeypatch.setattr(settings(), "backup_root", tmp_path)
    for i in range(15):
        (tmp_path / f"full-20261022T000000Z-{i:08x}.kcb").write_bytes(b"KCB1synthetic" + bytes([i]))
    files = sorted(tmp_path.glob("*.kcb"))
    request_job(client)
    job = backup_jobs.claim(scheduled=True)
    with pytest.raises(Problem):
        backup_runner.publish(job["id"], "../postgres.dump")
    assert backup_runner.publish(job["id"], files[-1].name)["copied"] == 1
    assert len(cloud[0]) == 1  # Older files are only copied by explicit sync.
    assert backup_runner.prune_plan(job["id"]) == {"removable": [], "retained_unverified": 1}
    store = connection_store(conn["id"], destination["namespace"])
    publish_file(store, files[0])
    assert backup_runner.prune_plan(job["id"]) == {"removable": [files[0].name], "retained_unverified": 0}
    cloud[0][store.prefix + files[0].name] = b"corrupt"
    with pytest.raises(Problem):
        backup_runner.prune_plan(job["id"])
    assert len(list(tmp_path.glob("*.kcb"))) == 15
