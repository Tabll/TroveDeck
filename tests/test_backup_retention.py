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


def test_enrollment_keeps_upgrades_but_reports_cannot_pin_and_reenrollment_is_stable(folders, package):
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
    fresh = retention.read_catalog(root / CATALOG)
    assert retention.enroll(root, remote, ID, fresh, jobs, cutoff) == 3
    preview = retention.plan(root, fresh, NOW, remote, ID)
    assert not (root / CATALOG).exists()
    assert set(fresh["pins"]) == {names[-2], names[23]}
    assert preview.summary["server_full"] == 4
    assert preview.summary["server_protected"] == 1
    assert preview.summary["nas_protected"] == 2
    assert preview.fingerprint == retention.plan(root, fresh, NOW, remote, ID).fingerprint
    retention.apply(root, fresh, preview, remote, ID)
    assert (root / CATALOG).stat().st_mode & 0o777 == 0o600
    assert retention.inventory(local) == {*names[:3], names[23]}
    assert retention.inventory(remote) >= retention.inventory(local) | {names[-2]}
    assert all(
        (remote / n).read_bytes() == b"untouched" for n in ["other.kcb", "foreign.partial", "notes.txt"]
    )
    next_plan = retention.plan(root, retention.read_catalog(root / CATALOG), NOW, remote, ID)
    assert not next_plan.local and not next_plan.remote
    reloaded = retention.read_catalog(root / CATALOG)
    retention.enroll(root, remote, ID, reloaded, jobs)
    assert reloaded == fresh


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

    # Recreate a pre-window NAS catalog. Only protection changes, no file is due yet.
    earlier = {
        "version": 1,
        "nas": retention._hash(ID),
        "files": dict.fromkeys(names, proof["sha256"]),
        "pins": sorted(names),
    }
    retention.write_json(root / CATALOG, earlier)
    for name in names[:4]:
        install_point(root, name, package)
    migration = tool.manage(root, None, None)
    assert migration["released"] == migration["upgrades"] == migration["upgrade_limit"] == 3
    assert migration["server_removed"] == migration["nas_removed"] == 0
    assert retention.read_catalog(root / CATALOG) == earlier
    # Even when the predicted deletion set is identical, the authorization is stale.
    earlier["pins"].remove(names[-1])
    retention.write_json(root / CATALOG, earlier)
    with pytest.raises(ValueError, match="preview_changed"):
        tool.manage(root, migration["fingerprint"], None)
    reviewed = tool.manage(root, None, None)
    assert reviewed["released"] == 2
    assert tool.manage(root, reviewed["fingerprint"], None)["applied"]
    assert tool.manage(root, None, None)["released"] == 0
    assert set(retention.read_catalog(root / CATALOG)["pins"]) == set(names[:3])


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


def install_point(root, name, package, when=None, state="success"):
    stamp = (when or retention.timestamp(name)).strftime(retention.STAMP)
    receipt = root / "private" / f"application-before-{stamp}.checkpoint"
    record = {"filename": name, "sha256": hashlib.sha256(package).hexdigest()}
    if state is not None:
        record["state"] = state
    retention.write_json(receipt, record)
    return receipt


def test_active_nas_requires_review_then_imports_legacy_once_without_report_pins(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 70)
    catalog["pins"] = sorted(names[40:])
    for name in names[41:]:
        when = retention.timestamp(name).strftime(retention.STAMP)
        (root / "private" / f"application-before-{when}.tar.gz").touch()
    (root / "reports/history.json").write_text(json.dumps({"anchors": names[40:]}))
    install_point(root, names[39], package, state=None)
    install_point(root, names[0], package)
    retention.write_json(root / CATALOG, catalog)
    automatic = retention.plan(root, catalog, NOW, remote, ID)
    assert automatic.summary["upgrade_review"]
    assert not (automatic.local | automatic.remote) & set(names[39:])
    history = dict.fromkeys(names, len(package))
    retention.enroll(root, remote, ID, catalog, history)
    assert retention.read_catalog(root / CATALOG)["version"] == 1
    reviewed = retention.plan(root, catalog, NOW, remote, ID)
    assert not reviewed.summary["upgrade_review"]
    assert set(catalog["pins"]) == {names[0], names[39], names[41]}
    assert set(names[40:]) - {names[41]} <= reviewed.remote
    retention.apply(root, catalog, reviewed, remote, ID)
    # An old report and source archives remain on disk. Neither may move the window on rerun.
    previous = retention.read_catalog(root / CATALOG)
    assert previous["version"] == 2
    assert retention.inventory(local) == {*names[:3], names[39], names[41]}
    assert retention.inventory(remote) == retention.nas_keep(names, NOW.date()) | set(previous["pins"])
    retention.enroll(root, remote, ID, previous, history)
    assert previous == catalog
    again = retention.plan(root, previous, NOW, remote, ID)
    assert not again.local and not again.remote


def test_roll_in_install_order_and_keep_released_daily_or_weekly_points(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 65)
    catalog.update(version=2, upgrades={})
    # A reused, earlier backup can be the latest successful installation's checkpoint.
    for age, index in enumerate([49, 42, 47, 4, 1]):
        install_point(root, names[index], package, NOW - dt.timedelta(hours=age))
    plan = retention.plan(root, catalog, NOW, remote, ID)
    assert set(catalog["pins"]) == {names[49], names[42], names[47]}
    assert names[4] in plan.local and names[4] not in plan.remote
    assert names[0] not in plan.local | plan.remote
    retention.apply(root, catalog, plan, remote, ID)
    # Superseded receipts can point to files no longer present.
    for i in range(3):
        install_point(root, names[i], package, NOW + dt.timedelta(minutes=i + 1))
        catalog = retention.read_catalog(root / CATALOG)
        next_plan = retention.plan(root, catalog, NOW + dt.timedelta(minutes=i + 1), remote, ID)
        retention.apply(root, catalog, next_plan, remote, ID)
        assert len(catalog["upgrades"]) == 3
    assert set(catalog["pins"]) == set(names[:3])
    assert retention.inventory(local) == set(names[:3])
    assert retention.inventory(remote) == retention.nas_keep(names, NOW.date())
    assert not set(names[42:]) & catalog["files"].keys()
    assert not retention.plan(root, catalog, NOW + dt.timedelta(minutes=4), remote, ID).remote


def test_pending_or_interrupted_upgrade_keeps_old_recovery_points(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 50)
    catalog.update(version=2, upgrades={})
    for name in names[-3:]:
        install_point(root, name, package)
    retention.plan(root, catalog, NOW, remote, ID)
    retention.write_json(root / CATALOG, catalog)
    before = (root / CATALOG).read_bytes()
    receipt = install_point(root, names[1], package, state="pending")
    for _ in range(2):
        with pytest.raises(ValueError, match="upgrade_not_confirmed"):
            retention.plan(root, catalog, NOW, remote, ID)
        assert (root / CATALOG).read_bytes() == before
        assert retention.inventory(remote) == retention.inventory(local) == set(names)
    install_point(root, names[0], package)
    decision = retention.plan(root, catalog, NOW, remote, ID)
    assert set(catalog["pins"]) == {names[0], *names[-3:-1]}
    assert names[-1] in decision.local & decision.remote
    assert json.loads(receipt.read_text())["state"] == "pending"


@pytest.mark.parametrize("issue", ["unknown_state", "bad_digest", "future", "changed", "link", "clock"])
def test_invalid_receipt_does_not_advance_window(issue, folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 10)
    catalog.update(version=2, upgrades={})
    receipt = install_point(root, names[3], package)
    retention.plan(root, catalog, NOW, remote, ID)
    retention.write_json(root / CATALOG, catalog)
    if issue == "unknown_state":
        install_point(root, names[0], package, state="maybe")
    elif issue == "bad_digest":
        install_point(root, names[0], b"changed")
    elif issue == "future":
        install_point(root, names[0], package, NOW + dt.timedelta(days=1))
    elif issue == "changed":
        install_point(root, names[4], package, retention.timestamp(names[3]))
    elif issue == "link":
        os.link(receipt, root / "untrusted")
    elif issue == "clock":
        install_point(root, names[0], package, NOW - dt.timedelta(seconds=1))
    with pytest.raises(ValueError):
        retention.plan(root, retention.read_catalog(root / CATALOG), NOW, remote, ID)
    assert retention.read_catalog(root / CATALOG) == catalog
    assert retention.inventory(local) == retention.inventory(remote) == set(names)


def test_review_must_not_release_unattributed_list_or_accept_changed_state(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 7)
    catalog["pins"] = sorted(names[3:])
    with pytest.raises(ValueError, match="incomplete_upgrade_history"):
        retention.enroll(root, remote, ID, catalog, dict.fromkeys(names, len(package)))
    reviewed = retention.plan(root, catalog, NOW, remote, ID)
    retention.write_json(root / CATALOG, catalog)
    with pytest.raises(ValueError, match="retention_catalog_changed"):
        retention.apply(root, catalog, reviewed, remote, ID)
    assert retention.inventory(local) == retention.inventory(remote) == set(names)


def test_server_only_duplicate_receipts_and_regular_tier_overlap(folders, package):
    root, local, _ = folders
    catalog, names = seed(folders, package, 8)
    catalog["nas"] = None
    install_point(root, names[7], package)
    install_point(root, names[5], package)
    install_point(root, names[5], package, NOW - dt.timedelta(hours=2))
    install_point(root, names[0], package)
    decision = retention.plan(root, catalog, NOW)
    assert len(catalog["upgrades"]) == 3
    assert set(catalog["pins"]) == {names[0], names[5]}
    retention.apply(root, catalog, decision)
    assert retention.inventory(local) == {*names[:3], names[5]}
    assert not retention.plan(root, catalog, NOW).local


@pytest.mark.parametrize("issue", ["too_many", "not_pinned", "malformed", "downgrade", "future_backup"])
def test_broken_upgrade_catalog_is_rejected(issue, folders, package):
    root, _, _ = folders
    catalog, names = seed(folders, package)
    records = {retention.timestamp(n).strftime(retention.STAMP): n for n in names[:3]}
    catalog.update(version=2, upgrades=records, pins=sorted(records.values()))
    if issue == "too_many":
        records[retention.timestamp(names[3]).strftime(retention.STAMP)] = names[3]
        catalog["pins"] = sorted(records.values())
    elif issue == "not_pinned":
        catalog["pins"] = []
    elif issue == "malformed":
        records["invalid"] = records.pop(NOW.strftime(retention.STAMP))
    elif issue == "downgrade":
        catalog["version"] = 1
    elif issue == "future_backup":
        records[retention.timestamp(names[4]).strftime(retention.STAMP)] = records.pop(
            NOW.strftime(retention.STAMP)
        )
    retention.write_json(root / CATALOG, catalog)
    with pytest.raises(ValueError):
        retention.read_catalog(root / CATALOG)


def test_new_upgrade_between_preview_and_commit_stops_deletion(folders, package):
    root, local, remote = folders
    catalog, names = seed(folders, package, 40)
    catalog.update(version=2, upgrades={})
    decision = retention.plan(root, catalog, NOW, remote, ID)
    assert names[-1] in decision.local & decision.remote
    install_point(root, names[-1], package)
    with pytest.raises(ValueError, match="retention_catalog_changed"):
        retention.apply(root, catalog, decision, remote, ID)
    assert retention.inventory(local) == retention.inventory(remote) == set(names)
    second = retention.plan(root, catalog, NOW, remote, ID)
    assert second.fingerprint != decision.fingerprint
    assert names[-1] not in second.local | second.remote


def test_active_pin_readback_required_even_if_no_file_is_due_for_deletion(folders, package):
    root, _, remote = folders
    catalog, names = seed(folders, package, 3)
    catalog.update(version=2, upgrades={})
    install_point(root, names[2], package)
    preview = retention.plan(root, catalog, NOW, remote, ID)
    assert not preview.local and not preview.remote
    (remote / names[2]).write_bytes(package[:-1] + bytes([package[-1] ^ 1]))
    with pytest.raises(ValueError, match="checkpoint_digest_mismatch"):
        retention.apply(root, catalog, preview, remote, ID)
    assert not (root / CATALOG).exists()


def test_released_object_copy_still_needs_verification_at_current_destination(folders, package):
    root, local, _ = folders
    catalog, names = seed(folders, package, 10)
    catalog["nas"] = None
    for name in names[-4:]:
        install_point(root, name, package)
    decision = retention.plan(root, catalog, NOW, cloud_verified=set(names) - {names[-1]})
    assert names[-1] not in catalog["pins"] and names[-1] not in decision.local
    retention.apply(root, catalog, decision)
    assert retention.inventory(local) == set(names[:3] + names[-4:])
    verified = retention.plan(root, catalog, NOW, cloud_verified=set(names))
    assert verified.local == {names[-1]} and not verified.remote


def test_real_rotation_converges_after_multiple_successful_installations(folders, package):
    root, local, remote = folders
    current = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    initial = [checkpoint(current - dt.timedelta(days=d)) for d in [60, 59, 58]]
    records = []
    for name in initial:
        install_point(root, name, package)
        records.append(name)
    for name in [*initial, checkpoint(current - dt.timedelta(hours=2))]:
        (local / name).write_bytes(package)
        (remote / name).write_bytes(package)
    catalog = catalog_for(root, retention.inventory(local), package)
    catalog.update(version=2, upgrades={})
    retention.write_json(root / CATALOG, catalog)
    config = {"KB_NAS_BACKUP_DIRECTORY": str(remote), "KB_NAS_BACKUP_STORAGE_ID": ID}
    for step in range(10):
        when = current - dt.timedelta(minutes=10 - step)
        upgrade = checkpoint(when)
        sql = checkpoint(when, "database")
        for name in (upgrade, sql):
            (local / name).write_bytes(package)
            (remote / name).write_bytes(package)
        retention.rotate(root, upgrade, "nas", config)
        records.append(upgrade)
        install_point(root, upgrade, package)
        summary = retention.rotate(root, sql, "nas", config)
        assert summary["nas_protected"] == summary["server_protected"] == 3
        assert summary["unmanaged"] == 0
        catalog = retention.read_catalog(root / CATALOG)
        assert set(catalog["pins"]) == set(records[-3:])
        assert set(records[-3:]) <= retention.inventory(local) <= retention.inventory(remote)
        assert len(catalog["upgrades"]) == 3
        assert set(catalog["files"]) == retention.inventory(remote)
    assert set(initial).isdisjoint(retention.inventory(remote))
