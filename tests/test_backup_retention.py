"""Retention safety and stability using encrypted synthetic checkpoints only."""

import datetime as dt
import hashlib
import io
import json
import os
import shutil

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from knowledgecenter import backup_crypto
from knowledgecenter import backup_retention as retention
from knowledgecenter.storage_guard import StorageOffline

NOW = dt.datetime(2026, 9, 20, 19, tzinfo=dt.UTC)
ID = "synthetic-nas"
CATALOG = "private/backup-retention.json"


def checkpoint(when=NOW, kind="full", suffix=1):
    return f"{kind}-{when.strftime(retention.STAMP)}-{suffix:08x}.kcb"


@pytest.fixture
def package():
    key = X25519PrivateKey.generate()
    data = io.BytesIO()
    backup_crypto.encrypt(io.BytesIO(b"synthetic dump"), data, key.public_key().public_bytes_raw())
    return data.getvalue()


@pytest.fixture
def folders(tmp_path, monkeypatch):
    for name in ("private", "reports", "backups", "nas"):
        (tmp_path / name).mkdir()

    def mount(path, identity):
        if identity != ID or path != tmp_path / "nas":
            raise StorageOffline("wrong_nas")

    monkeypatch.setattr(retention, "require_nas_mount", mount)
    return tmp_path, tmp_path / "backups", tmp_path / "nas"


def catalog_for(root, names, data, enabled=True):
    catalog = retention.read_catalog(root / CATALOG)
    catalog["files"] = dict.fromkeys(names, hashlib.sha256(data).hexdigest())
    if enabled:
        catalog["nas"] = retention._hash(ID)
    return catalog


def seed(folders, data, count=5):
    root, local, remote = folders
    names = [checkpoint(NOW - dt.timedelta(days=n)) for n in range(count)]
    for name in names:
        (local / name).write_bytes(data)
        (remote / name).write_bytes(data)
    return catalog_for(root, names, data), names


def test_stable_tiers_across_year_week_and_repeated_rotation():
    names = set()
    for day in range(180):
        today = NOW + dt.timedelta(days=day)
        for hour in range(24):
            names.add(checkpoint(today.replace(hour=hour), "database"))
        daily = [checkpoint(today.replace(hour=h)) for h in (8, 19)]
        names.update(daily)
        keep = retention.nas_keep(names, today.date())
        if day >= 40:
            assert sum(n.startswith("database-") for n in keep) == 24
            full = sorted(n for n in keep if n.startswith("full-"))
            assert len(full) == 11
            assert {retention.timestamp(n).date() for n in full[-7:]} == {
                today.date() - dt.timedelta(days=n) for n in range(7)
            }
            assert len({retention.timestamp(n).isocalendar()[:2] for n in full[:4]}) == 4
            assert all(retention.timestamp(n).hour == 19 for n in full)
        names = keep


def test_enrollment_pins_upgrade_history_and_explicit_receipts_then_is_idempotent(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 52)
    jobs = {name: len(package) for name in names[:-3]}
    for name in names[-3:]:
        (local / name).unlink()
        when = retention.timestamp(name).timestamp()
        os.utime(remote / name, (when, when + 20))
    for name in ["other.kcb", "foreign.partial", "notes.txt"]:
        (remote / name).write_bytes(b"untouched")
    # Legacy upgrade archive, named proof and durable post-upgrade receipt.
    release = retention.timestamp(names[-2]) + dt.timedelta(minutes=15)
    (root / "private" / f"application-before-{release.strftime(retention.STAMP)}.tar.gz").touch()
    (root / "reports/backup-verification.json").write_text(json.dumps({"filename": names[17]}))
    receipt = {"filename": names[23], "sha256": catalog["files"][names[23]]}
    retention.write_json(root / "private/application-before-20260912T123456Z.checkpoint", receipt)
    fresh = retention.read_catalog(root / CATALOG)
    assert retention.enroll(root, remote, ID, fresh, jobs) == 0
    assert not set(names[-3:]) & fresh["files"].keys()
    cutoff = retention.timestamp(names[-4])
    assert retention.enroll(root, remote, ID, fresh, jobs, cutoff) == 3
    preview = retention.plan(root, fresh, NOW, remote, ID)
    assert not (root / CATALOG).exists()
    assert set(fresh["pins"]) == {names[-2], names[17], names[23]}
    assert preview.summary["server_full"] == 5
    assert preview.summary["server_protected"] == 2
    assert preview.summary["nas_protected"] == 3
    assert preview.fingerprint == retention.plan(root, fresh, NOW, remote, ID).fingerprint
    retention.apply(root, fresh, preview, remote, ID)
    assert (root / CATALOG).stat().st_mode & 0o777 == 0o600
    assert retention.inventory(local) == {*names[:3], names[17], names[23]}
    assert retention.inventory(remote) >= retention.inventory(local) | {names[-2]}
    assert all(
        (remote / n).read_bytes() == b"untouched" for n in ["other.kcb", "foreign.partial", "notes.txt"]
    )
    next_plan = retention.plan(root, retention.read_catalog(root / CATALOG), NOW, remote, ID)
    assert not next_plan.local and not next_plan.remote


def test_nas_is_opt_in_and_keeps_server_overflow_from_same_day(folders, package):
    root, local, remote = folders
    names = [checkpoint(NOW - dt.timedelta(minutes=n)) for n in range(6)]
    old = checkpoint(NOW - dt.timedelta(days=80))
    for name in names:
        (local / name).write_bytes(package)
        (remote / name).write_bytes(package)
    (remote / old).write_bytes(package)
    catalog = catalog_for(root, names + [old], package, enabled=False)
    first = retention.plan(root, catalog, NOW, remote, ID)
    assert first.local == set(names[3:]) and not first.remote
    catalog["nas"] = retention._hash(ID)
    second = retention.plan(root, catalog, NOW, remote, ID)
    assert second.remote == {old, *names[3:]}
    assert not set(names[:3]) & second.remote
    assert second.fingerprint != first.fingerprint


def test_unknown_files_do_not_displace_real_backups_or_earn_retention_slots(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package)
    extra = checkpoint(NOW, suffix=2)
    (local / extra).write_bytes(package)
    (remote / extra).write_bytes(package)
    plan = retention.plan(root, catalog, NOW, remote, ID)
    assert plan.local == set(names[3:])
    assert plan.summary["unmanaged"] == 2 and extra not in plan.remote
    assert retention.plan(root, catalog, NOW, cloud_verified={names[3]}).local == {names[3]}


@pytest.mark.parametrize(
    "fault",
    [
        "offline",
        "changed_id",
        "missing",
        "hardlink",
        "symlink",
        "tamper",
        "pin",
        "receipt",
        "clock",
        "stale",
        "future",
        "missing_pin",
    ],
)
def test_unsafe_batch_never_starts(fault, folders, package, monkeypatch):
    root, local, remote = folders
    catalog, names = seed(folders, package)
    path = remote / names[-1]
    when = NOW
    if fault == "offline":
        monkeypatch.setattr(
            retention, "require_nas_mount", lambda *_: (_ for _ in ()).throw(StorageOffline())
        )
    elif fault == "changed_id":
        catalog["nas"] = retention._hash("different")
    elif fault == "missing":
        path.unlink()
    elif fault == "hardlink":
        os.link(path, root / "extra")
    elif fault == "symlink":
        path.unlink()
        path.symlink_to(local / names[-1])
    elif fault == "tamper":
        path.write_bytes(package[:-1] + bytes([package[-1] ^ 1]))
    elif fault == "pin":
        catalog["pins"] = [names[3]]
        (remote / names[3]).write_bytes(b"invalid")
    elif fault == "receipt":
        retention.write_json(
            root / "private/application-before-test.checkpoint", {"filename": names[3], "sha256": "f" * 64}
        )
    elif fault == "missing_pin":
        catalog["pins"] = [names[-1]]
        path.unlink()
        (local / names[-1]).unlink()
    elif fault == "clock":
        when = NOW - dt.timedelta(days=1)
    elif fault == "stale":
        when = NOW + dt.timedelta(hours=27)
    else:
        (local / names[0]).rename(local / checkpoint(NOW + dt.timedelta(days=5)))
    before = (set(local.iterdir()), set(remote.iterdir()))
    with pytest.raises((OSError, ValueError)):
        decision = retention.plan(root, catalog, when, remote, ID)
        retention.apply(root, catalog, decision, remote, ID)
    assert before == (set(local.iterdir()), set(remote.iterdir()))


def test_malformed_and_hardlinked_catalog_cannot_disable_protection(folders):
    root, _, _ = folders
    path = root / CATALOG
    retention.write_json(path, {"version": 1, "pins": ["../untrusted"], "files": {}, "nas": None})
    with pytest.raises(ValueError):
        retention.read_catalog(path)
    os.link(path, root / "extra")
    with pytest.raises(ValueError):
        retention.read_catalog(path)


def test_legacy_adoption_checks_size_epoch_and_timestamp(folders, package):
    root, local, remote = folders
    _, names = seed(folders, package)
    (local / names[-1]).unlink()
    jobs = dict.fromkeys(names[:-1], len(package))
    for cutoff, reason in [(NOW, "overlaps"), (retention.timestamp(names[-2]), "timestamp")]:
        with pytest.raises(ValueError, match=reason):
            retention.enroll(root, remote, ID, retention.read_catalog(root / CATALOG), jobs, cutoff)
    jobs[names[0]] += 1
    with pytest.raises(ValueError, match="size"):
        retention.enroll(root, remote, ID, retention.read_catalog(root / CATALOG), jobs)
    assert not (root / CATALOG).exists()


def test_only_valid_kcb1_framing_and_utc_names_are_eligible(folders, package):
    _, local, _ = folders
    path = local / checkpoint()
    for invalid in [
        b"plaintext",
        package[:-1],
        package + b"extra",
        b"FAKE" + package[4:],
        package[:76] + b"D\xff\xff\xff\xff" + package[81:],
    ]:
        path.write_bytes(invalid)
        with pytest.raises(ValueError):
            retention.inspect_file(path)
    for invalid in ["../" + path.name, path.name.replace("0920", "1301"), "dump.kcb"]:
        with pytest.raises(ValueError):
            retention.timestamp(invalid)


def test_no_unlink_when_nas_disappears_after_batch_was_hashed(folders, package, monkeypatch):
    root, local, remote = folders
    catalog, names = seed(folders, package)
    decision = retention.plan(root, catalog, NOW, remote, ID)

    def offline(*args):
        if (root / CATALOG).exists():
            raise StorageOffline()

    monkeypatch.setattr(retention, "require_nas_mount", offline)
    with pytest.raises(StorageOffline):
        retention.apply(root, catalog, decision, remote, ID)
    assert set(names) == retention.inventory(remote) == retention.inventory(local)


def test_automatic_rotation_after_success_removes_only_registered_files(folders, package):
    root, local, remote = folders
    current = dt.datetime.now(dt.UTC)
    names = [checkpoint(current - dt.timedelta(hours=i), "database") for i in range(27)]
    names += [checkpoint(current)]
    for name in names:
        (local / name).write_bytes(package)
        shutil.copyfile(local / name, remote / name)
    retention.write_json(root / CATALOG, catalog_for(root, names[1:], package))
    config = {"KB_NAS_BACKUP_DIRECTORY": str(remote), "KB_NAS_BACKUP_STORAGE_ID": ID}
    summary = retention.rotate(root, names[0], "nas", config)
    assert summary["server_removed"] == summary["nas_removed"] == 3
    assert summary["server_database"] == summary["nas_database"] == 24
    assert retention.inventory(remote) == retention.inventory(local) == set(names[:24] + names[-1:])
    assert not retention.rotate(root, names[0], "nas", config)["server_removed"]
    with pytest.raises(ValueError, match="missing_cloud"):
        retention.rotate(root, names[0], "object", {})


def test_manage_requires_fresh_proof_and_identical_reviewed_plan(folders, package, monkeypatch):
    import importlib.util

    from knowledgecenter import storage_guard

    spec = importlib.util.spec_from_file_location("manage", "tools/ops/manage_backup_retention.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    root, local, remote = folders
    monkeypatch.setattr(storage_guard, "require_nas_mount", retention.require_nas_mount)
    monkeypatch.setattr(tool.sys, "dont_write_bytecode", True)
    deploy = root / "app/deploy"
    deploy.mkdir(parents=True)
    (deploy / "backup.py").write_text("""
import json
from pathlib import Path
ROOT = Path(__file__).parents[2]
def storage_configuration():
    return {"KB_NAS_BACKUP_DIRECTORY": str(ROOT / "nas"), "KB_NAS_BACKUP_STORAGE_ID": "synthetic-nas"}
def runner(command, *args):
    assert command in ("inventory", "verify")
    return json.loads((ROOT / (command + ".json")).read_bytes())
""")
    current = dt.datetime.now(dt.UTC)
    names = [checkpoint(current - dt.timedelta(days=n)) for n in range(6)]
    for name in names:
        (local / name).write_bytes(package)
        (remote / name).write_bytes(package)
    history = {"destination": {"mode": "nas"}, "jobs": dict.fromkeys(names, len(package))}
    (root / "inventory.json").write_text(json.dumps(history))
    proof = {
        "filename": names[0],
        "sha256": hashlib.sha256(package).hexdigest(),
        "destination": history["destination"],
    }
    (root / "verify.json").write_text(json.dumps(proof))
    report = root / "reports/backup-verification.json"
    proof.update(job_id="synthetic", status="success")
    for when in [current - dt.timedelta(hours=2), current + dt.timedelta(minutes=30)]:
        report.write_text(json.dumps({**proof, "completed_at": when.isoformat()}))
        with pytest.raises(ValueError, match="fresh_verified_full"):
            tool.manage(root, None, None)
    report.write_text(json.dumps({**proof, "completed_at": current.isoformat()}))
    preview = tool.manage(root, None, None)
    assert not preview["applied"] and preview["server_removed"] == 3
    assert not (root / CATALOG).exists()
    assert all(n not in json.dumps(preview) for n in names)
    new = remote / checkpoint(current, "database")
    new.write_bytes(package)
    with pytest.raises(ValueError, match="preview_changed"):
        tool.manage(root, preview["fingerprint"], None)
    assert len(retention.inventory(local)) == len(names)
    new.unlink()
    assert tool.manage(root, preview["fingerprint"], None)["applied"]
    assert len(retention.inventory(local)) == 3
    assert tool.manage(root, None, None)["server_removed"] == 0
    with pytest.raises(ValueError, match="preview_changed"):
        tool.manage(root, preview["fingerprint"], None)


def test_replaced_inode_is_rejected_at_commit(folders, package, monkeypatch):
    root, local, remote = folders
    catalog, names = seed(folders, package)
    decision = retention.plan(root, catalog, NOW, remote, ID)
    original = retention.write_json

    def swap(path, value):
        original(path, value)
        temp = local / "temporary"
        temp.write_bytes(package)
        temp.replace(local / min(decision.local))

    monkeypatch.setattr(retention, "write_json", swap)
    with pytest.raises(ValueError, match="checkpoint_changed"):
        retention.apply(root, catalog, decision, remote, ID)
    assert retention.inventory(local) == retention.inventory(remote) == set(names)
