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
            "docker",
            "container",
            "inspect",
            "--format",
            "{{.Config.Image}} {{.Image}}",
            identity,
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
    monkeypatch.setattr(
        backup_job,
        "run_helper",
        lambda *args: SimpleNamespace(stdout=b'{"storage_mode":"filesystem","files":0,"bytes":0}'),
    )
    calls = []

    def runner(command, *args):
        calls.append([command])
        return (
            {"job": {"id": "synthetic-job", "kind": "full", "destination": {"mode": "local"}}}
            if command == "claim"
            else {"ok": True}
        )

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
    monkeypatch.setattr(
        backup_job, "run", lambda *a, **kw: pytest.fail("Sync must not stop services or export SQL")
    )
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


def test_idle_heartbeat_is_from_successful_scheduled_poll_only(tmp_path, monkeypatch):
    (tmp_path / "private").mkdir()
    monkeypatch.setattr(backup_job, "ROOT", tmp_path)
    monkeypatch.setattr(backup_job, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(backup_job.signal, "signal", lambda *args: None)
    monkeypatch.setattr(backup_job, "cleanup_helpers", lambda: None)
    monkeypatch.setattr(backup_job.sys, "argv", ["backup.py", "--scheduled"])
    pulse = tmp_path / "backups/heartbeat.json"

    def fail(*args):
        raise backup_job.RunnerFailure("unavailable")

    monkeypatch.setattr(backup_job, "runner", fail)
    with pytest.raises(backup_job.RunnerFailure):
        backup_job.main()
    assert not pulse.exists()
    monkeypatch.setattr(backup_job, "runner", lambda *args: {"job": None})
    backup_job.main()
    assert list(json.loads(pulse.read_bytes())) == ["at"]
    assert not (tmp_path / "backups/retention.json").exists()


@pytest.mark.parametrize("fault", [None, "commit", "retention"])
def test_fresh_dump_must_commit_before_rotation(tmp_path, monkeypatch, fault):
    (tmp_path / "private").mkdir()
    (tmp_path / "private/compose.env").touch()
    for name in ("uv.lock", "web/package-lock.json", "services/models/constraints.txt", "deploy/compose.yml"):
        path = tmp_path / "app" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    backups = tmp_path / "backups"
    monkeypatch.setattr(backup_job, "ROOT", tmp_path)
    monkeypatch.setattr(backup_job, "BACKUPS", backups)
    monkeypatch.setattr(backup_job.signal, "signal", lambda *args: None)
    monkeypatch.setattr(backup_job.sys, "argv", ["backup.py", "--scheduled"])
    monkeypatch.setattr(backup_job, "cleanup_helpers", lambda: None)
    events = []

    def runner(action, *args):
        events.append(action)
        if action == "claim":
            return {"job": {"kind": "database", "id": "test-job", "destination": {"mode": "local"}}}
        assert (
            action == "finish" and json.loads((backups / "status.json").read_bytes())["status"] == "success"
        )
        if fault == "commit":
            raise backup_job.RunnerFailure("commit_failed")
        return {"ok": True}

    def run(args, **kwargs):
        if "encrypt" in args:
            kwargs["stdout"].write(b"KCB1synthetic")
        if "pg_dump" in args:
            kwargs["stdout"].write(b"synthetic")
        return SimpleNamespace(stdout=b"180006")

    def rotate(root, name, mode, config, cloud_verified):
        events.append("rotate")
        assert root == tmp_path and mode == "local" and cloud_verified is None
        assert (backups / name).read_bytes() == b"KCB1synthetic"
        if fault == "retention":
            raise RuntimeError("private-data")
        return {"server_removed": 0}

    monkeypatch.setattr(backup_job, "runner", runner)
    monkeypatch.setattr(backup_job, "run", run)
    monkeypatch.setattr(
        backup_job,
        "run_helper",
        lambda *_: SimpleNamespace(stdout=b'{"revision":"test","collection":"test"}'),
    )
    monkeypatch.setattr(
        backup_job.subprocess,
        "Popen",
        lambda *args, **kw: SimpleNamespace(
            stdout=SimpleNamespace(close=lambda: None), wait=lambda: 0, poll=lambda: 0
        ),
    )
    monkeypatch.setattr(backup_job.backup_retention, "rotate", rotate)
    if fault:
        with pytest.raises(SystemExit if fault == "retention" else backup_job.RunnerFailure):
            backup_job.main()
    else:
        backup_job.main()
    record = backups / "retention.json"
    assert len(list(backups.glob("*.kcb"))) == 1 and not list(backups.glob("*.partial"))
    if fault == "commit":
        assert events == ["claim", "finish"]
        assert json.loads(record.read_bytes())["status"] == "failed"
    else:
        assert events == ["claim", "finish", "rotate"]
        assert json.loads(record.read_bytes())["status"] == ("failed" if fault else "success")
        assert "private-data" not in record.read_text()
        assert json.loads((backups / "status.json").read_bytes())["status"] == "success"
