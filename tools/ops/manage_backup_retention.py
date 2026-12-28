"""Review or enable NAS retention. Run locally on the host under the maintenance lock."""

import argparse
import datetime as dt
import fcntl
import importlib.util
import json
import os
import sys
from pathlib import Path


def manage(root, expected, legacy_before):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("host_backup", root / "app/deploy/backup.py")
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)
    from knowledgecenter import backup_retention as retention
    from knowledgecenter.storage_guard import require_nas_mount

    if root.resolve() != backup.ROOT.resolve():
        raise ValueError("wrong_project_root")
    config = backup.storage_configuration()
    remote = Path(config["KB_NAS_BACKUP_DIRECTORY"])
    identity = config["KB_NAS_BACKUP_STORAGE_ID"]
    require_nas_mount(remote, identity)
    proof = json.loads((root / "reports/backup-verification.json").read_bytes())
    if proof["status"] != "success":
        raise ValueError("verified_backup_required")
    verified = backup.runner("verify", "--job-id", proof["job_id"])
    history = backup.runner("inventory")
    if (
        verified["destination"] != history["destination"]
        or verified["sha256"] != proof["sha256"]
        or verified["filename"] != proof["filename"]
        or verified["filename"] not in history["jobs"]
        or retention.inspect_file(remote / verified["filename"])[0] != proof["sha256"]
    ):
        raise ValueError("verified_backup_changed")
    catalog = retention.read_catalog(root / "private/backup-retention.json")
    previous_pins = set(catalog["pins"])
    before = (
        dt.datetime.strptime(legacy_before, retention.STAMP).replace(tzinfo=dt.UTC) if legacy_before else None
    )
    legacy = retention.enroll(root, remote, identity, catalog, history["jobs"], before)
    if (
        catalog["files"].get(verified["filename"]) != verified["sha256"]
        or retention.inspect_file(root / "backups" / verified["filename"])[0] != verified["sha256"]
    ):
        raise ValueError("unregistered_recovery_point")
    now = dt.datetime.now(dt.UTC)
    if not dt.timedelta(0) <= now - dt.datetime.fromisoformat(proof["completed_at"]) <= dt.timedelta(hours=1):
        raise ValueError("fresh_verified_full_required")
    decision = retention.plan(root, catalog, now, remote, identity)
    if os.path.lexists(root / "private/rollback-retention.json"):
        # The manual NAS path must not bypass the application checks made by the timer.
        from knowledgecenter import rollback_retention

        rollback_retention.plan(root, catalog, now, remote, identity, automatic=True)
    if verified["filename"] in decision.local | decision.remote:
        raise ValueError("unprotected_recovery_point")
    if expected is not None:
        if decision.fingerprint != expected:
            raise ValueError("retention_preview_changed")
        retention.report(root, "running")
        try:
            if backup.runner("inventory") != history:
                raise ValueError("retention_preview_changed")
            retention.apply(root, catalog, decision, remote, identity)
        except Exception:
            retention.report(root, "failed")
            raise
        retention.report(
            root,
            "success",
            rollback_required=os.path.lexists(root / "private/rollback-retention.json"),
            special_required=os.path.lexists(root / "private/special-retention.json"),
            **decision.summary,
        )
    return {
        "applied": expected is not None,
        "legacy": legacy,
        "upgrade_limit": retention.UPGRADE_LIMIT,
        "upgrades": len(catalog["upgrades"]),
        "released": len(previous_pins.difference(catalog["pins"])),
        "fingerprint": decision.fingerprint,
        **decision.summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--apply", help="Exact fingerprint from a matching read-only preview")
    parser.add_argument(
        "--legacy-before", help="Optional UTC cutoff YYYYMMDDTHHMMSSZ for pre-queue NAS history"
    )
    args = parser.parse_args()
    os.umask(0o077)
    with (args.root / "private/backup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = manage(args.root, args.apply, args.legacy_before)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Do not echo paths, job IDs, credentials or subprocess output.
        raise SystemExit(
            "Retention stopped. Inspect the mount, proof, inventory and preview. " + type(error).__name__
        ) from None
