"""A failed database export must attempt service recovery and must never report success."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("backup_job", Path("deploy/backup.py"))
backup_job = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup_job)


@pytest.mark.parametrize("version", ["1.19.2", "1.20.4"])
def test_full_backup_records_actual_stopped_qdrant_container(monkeypatch, version):
    identity = "a" * 64
    tag, digest = f"qdrant/qdrant:v{version}", "sha256:" + "d" * 64

    def run(command, **kwargs):
        if command == [*backup_job.COMPOSE, "ps", "--all", "--quiet", "qdrant"]:
            return SimpleNamespace(stdout=f"{identity}\n".encode())
        assert command == [
            "docker", "container", "inspect", "--format", "{{.Config.Image}} {{.Image}}", identity
        ]
        return SimpleNamespace(stdout=f"{tag} {digest}\n".encode())

    monkeypatch.setattr(backup_job, "run", run)
    assert backup_job.qdrant_container_image() == {tag: digest}


@pytest.mark.parametrize("identities", [b"", b"1" * 64 + b"\n" + b"2" * 64])
def test_full_backup_rejects_missing_or_ambiguous_qdrant_container(monkeypatch, identities):
    monkeypatch.setattr(backup_job, "run", lambda *args, **kw: SimpleNamespace(stdout=identities))
    with pytest.raises(RuntimeError, match="ambiguous_qdrant_container"):
        backup_job.qdrant_container_image()


@pytest.mark.parametrize("resume_failure", [False, True])
def test_export_failure_recovers_writers_or_reports_recovery_failure(tmp_path, monkeypatch, resume_failure):
    (tmp_path / "private").mkdir()
    monkeypatch.setattr(backup_job, "ROOT", tmp_path)
    monkeypatch.setattr(backup_job, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(backup_job.signal, "signal", lambda *args: None)
    monkeypatch.setattr(backup_job, "cleanup_helpers", lambda: None)
    monkeypatch.setattr(backup_job, "run_helper", lambda *args: SimpleNamespace(stdout=b'{"storage_mode":"filesystem","files":0,"bytes":0}'))
    calls = []
    def runner(command, *args):
        calls.append([command])
        return {"job": {"id": "synthetic-job", "kind": "full", "destination": {"mode": "local"}}} if command == "claim" else {"ok": True}
    monkeypatch.setattr(backup_job, "runner", runner)

    def simulated_command(arguments, **kwargs):
        calls.append(arguments)
        if "pg_dump" in arguments or ("start" in arguments and resume_failure):
            raise RuntimeError("injected_operational_failure")
        return SimpleNamespace(stdout=b'{"storage_mode":"filesystem","files":0,"bytes":0}')

    monkeypatch.setattr(backup_job, "run", simulated_command)
    with pytest.raises(SystemExit, match="1"):
        backup_job.main()
    assert any("stop" in call for call in calls)
    assert any("pg_dump" in call for call in calls)
    assert any("start" in call and "--wait" in call for call in calls)
    state = json.loads((tmp_path / "backups/status.json").read_text())
    assert state["status"] == "failed" and "completed_at" not in state
    assert (state.get("step") == "resume_services") == resume_failure
    assert not list((tmp_path / "backups").glob("*.kcb"))
    assert ["finish"] in calls


@pytest.mark.parametrize("publish_failure", [False, True])
def test_sync_uses_independent_destination_without_stopping_services(tmp_path, monkeypatch, publish_failure):
    (tmp_path / "private").mkdir()
    (tmp_path / "backups").mkdir()
    # Old checkpoints must survive a failed sync; syncing alone never prunes.
    retained = tmp_path / "backups/full-20261022T000000Z-1234abcd.kcb"
    retained.write_bytes(b"KCB1synthetic")
    monkeypatch.setattr(backup_job, "ROOT", tmp_path)
    monkeypatch.setattr(backup_job, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(backup_job.signal, "signal", lambda *args: None)
    monkeypatch.setattr(backup_job, "cleanup_helpers", lambda: None)
    monkeypatch.setattr(backup_job, "run", lambda *a, **kw: pytest.fail("Sync must not stop services or export SQL"))
    calls = []

    def runner(command, *args):
        calls.append(command)
        if command == "claim":
            return {"job": {"id": "synthetic-sync", "kind": "sync", "destination": {"mode": "object"}}}
        if command == "publish":
            if publish_failure:
                raise backup_job.RunnerFailure("storage_unavailable")
            return {"status": "success", "copied": 1, "verified": 0}
        return {"ok": True}

    monkeypatch.setattr(backup_job, "runner", runner)
    if publish_failure:
        with pytest.raises(SystemExit, match="1"):
            backup_job.main()
    else:
        backup_job.main()
    state = json.loads((tmp_path / "backups/status.json").read_text())
    assert state["destination"]["mode"] == "object"
    assert state["status"] == ("failed" if publish_failure else "success")
    assert retained.read_bytes() == b"KCB1synthetic"
    assert calls == ["claim", "publish", "finish"]
