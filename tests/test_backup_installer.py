"""Run the actual installer over synthetic directories, substituting only Docker and the host CLI."""

import datetime as dt
import hashlib
import json
import runpy
import subprocess
import sys
import tarfile

import pytest

from knowledgecenter import backup_retention as retention


@pytest.mark.parametrize(
    "fault",
    [
        "success",
        "destination",
        "tamper",
        "load",
        "wait",
        "wrong_image",
        "unhealthy",
        "worker",
        "rollback_tag",
        "rollback_source",
        "tag_collision",
        "old_mismatch",
        "interrupted_cleanup",
        "interrupted_special",
        "missing_special",
        "orphaned_stage",
        "invalid_special",
        "schema",
        "report",
    ],
)
def test_only_a_verified_installation_commits_the_upgrade(tmp_path, monkeypatch, fault):
    root = tmp_path
    for directory in ["private", "reports", "backups", "stage", "app/deploy"]:
        (root / directory).mkdir(parents=True)
    stage = root / "stage"
    (stage / "kc-application-amd64.tar").write_bytes(b"synthetic archive")
    with tarfile.open(stage / "knowledgecenter-release.tar.gz", "w:gz"):
        pass
    (root / "app/deploy/backup.py").write_text("""
from pathlib import Path
import json
def runner(command, *args):
    assert command == 'verify'
    return json.loads((Path(__file__).parents[2]/'verify.json').read_bytes())
""")
    when = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=2)
    name = "full-" + when.strftime(retention.STAMP) + "-0123abcd.kcb"
    payload = b"synthetic checkpoint"
    proof = {
        "filename": name,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "status": "success",
        "job_id": "test",
        "destination": {"mode": "local", "version": 1},
        "completed_at": when.isoformat(),
    }
    (root / "backups" / name).write_bytes(payload if fault != "tamper" else b"replaced")
    (root / "reports/backup-verification.json").write_text(json.dumps(proof))
    if fault == "destination":
        proof["destination"]["version"] += 1
    (root / "verify.json").write_text(json.dumps(proof))
    if fault == "report":
        (root / "reports/application-update.json").mkdir()
    monkeypatch.setenv("KC_ROOT", str(root))
    monkeypatch.setenv("KC_STAGE_DIR", str(stage))
    monkeypatch.setattr(sys, "argv", ["install_update.py", "--protect-checkpoint"])
    running = False
    old_id = "sha256:" + "a" * 64
    receipts = root / "private"
    if fault == "missing_special":
        retention.write_json(receipts / "special-retention.enabled", {"version": 1})
    if fault == "orphaned_stage":
        (receipts / ".retiring-pg17-synthetic").mkdir()
    if fault == "invalid_special":
        retention.write_json(receipts / "special-retention.json", {"retiring": None, "checksum": "invalid"})
    if fault in {"interrupted_cleanup", "interrupted_special"}:
        name = "special-retention.json" if fault == "interrupted_special" else "rollback-retention.json"
        retention.write_json(receipts / name, {"retiring": {"tags": {}}})

    def installed():
        return list(receipts.glob("*.checkpoint"))

    def docker(args, **kwargs):
        nonlocal running
        assert args[0] == "docker"
        if args[1] == "exec":
            schema = "0028" if running and fault == "schema" else "0029"
            return subprocess.CompletedProcess(args, 0, stdout=schema)
        assert json.loads(installed()[0].read_bytes())["state"] == "pending"
        if args[1] == "load":
            return subprocess.CompletedProcess(args, int(fault == "load"))
        if args[1] == "compose":
            assert "up" in args and "--wait" in args
            if fault == "wait":
                raise subprocess.CalledProcessError(1, args)
            running = True
            if fault == "rollback_source":
                installed()[0].with_suffix(".tar.gz").write_bytes(b"tampered")
        else:
            assert args[1] == "tag"
        return subprocess.CompletedProcess(args, 0)

    def inspect(args, **kwargs):
        assert args[0] == "docker"
        if args[1] == "image":
            if args[2] == "ls":
                if fault == "tag_collision":
                    now = dt.datetime.now(dt.UTC)
                    return "\n".join(
                        "knowledgecenter/service:rollback-"
                        + (now + dt.timedelta(seconds=i)).strftime(retention.STAMP)
                        for i in range(-5, 6)
                    )
                return ""
            if ":rollback-" in args[-1]:
                return "new" if fault == "rollback_tag" else old_id
            return "new" if running else old_id
        if args[1] == "compose":
            assert args[-3:-1] == ["ps", "--quiet"]
            return args[-1]
        assert args[1] == "container" and args[-1] in {"kb-service", "kb-worker"}
        if not running:
            return "different" if fault == "old_mismatch" else old_id
        if fault == "wrong_image":
            return "old true healthy"
        if args[-1] == "kb-worker":
            return "new false none" if fault == "worker" else "new true none"
        return "new true unhealthy" if fault == "unhealthy" else "new true healthy"

    monkeypatch.setattr(subprocess, "run", docker)
    monkeypatch.setattr(subprocess, "check_output", inspect)
    if fault == "success":
        runpy.run_path("tools/ops/install_update.py")
    else:
        with pytest.raises((RuntimeError, subprocess.CalledProcessError, IsADirectoryError)):
            runpy.run_path("tools/ops/install_update.py")
    if fault in (
        "destination",
        "tamper",
        "tag_collision",
        "old_mismatch",
        "interrupted_cleanup",
        "interrupted_special",
        "missing_special",
        "orphaned_stage",
        "invalid_special",
    ):
        assert not installed() and not list(receipts.glob("*.tar.gz"))
        return
    (receipt,) = installed()
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert receipt.with_suffix(".tar.gz").is_file()
    material = {
        "service": old_id,
        "worker": old_id,
        "source": hashlib.sha256(receipt.with_suffix(".tar.gz").read_bytes()).hexdigest(),
    }
    assert json.loads(receipt.read_bytes()) == {
        **({"rollback": material} if fault == "success" else {}),
        "filename": name,
        "sha256": proof["sha256"],
        "state": "success" if fault == "success" else "pending",
    }
    catalog = retention.read_catalog(root / "private/backup-retention.json")
    if fault == "success":
        retention.plan(root, catalog, dt.datetime.now(dt.UTC))
        assert catalog["pins"] == [name]
    else:
        with pytest.raises(ValueError, match="upgrade_not_confirmed"):
            retention.plan(root, catalog, dt.datetime.now(dt.UTC))
        assert not catalog["pins"]


def test_ordinary_upgrade_cannot_bypass_checkpoint(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["install_update.py"])
    with pytest.raises(SystemExit, match="protect-checkpoint"):
        runpy.run_path("tools/ops/install_update.py")
