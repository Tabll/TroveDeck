"""Preview and confirm application rollback retention on the host under backup.lock."""

import argparse
import datetime as dt
import fcntl
import importlib.util
import json
import os
import sys
from pathlib import Path


def manage(root, expected=None, *, adopt=False, revisions=()):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("host_backup", root / "app/deploy/backup.py")
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)
    from knowledgecenter import backup_retention as backups
    from knowledgecenter import rollback_retention as app

    if root.resolve() != backup.ROOT.resolve():
        raise ValueError("wrong_project_root")
    options = {"adopt": adopt, "revisions": revisions}
    try:
        if expected is not None:
            app.report(root, "running")
        catalog = backups.read_catalog(root / "private/backup-retention.json")
        if not catalog["pins"] or catalog["version"] != 2:
            raise ValueError("backup_rotation_required")
        target = backup.rollback_target(catalog)
        remote = identity = None
        if target["mode"] == "nas":
            config = backup.storage_configuration()
            remote = Path(config["KB_NAS_BACKUP_DIRECTORY"])
            identity = config["KB_NAS_BACKUP_STORAGE_ID"]
        elif target["mode"] not in {"object", "local"}:
            raise ValueError("invalid_backup_destination")
        decision = app.plan(root, catalog, dt.datetime.now(dt.UTC), remote, identity, **options)
        fingerprint = backups._hash([catalog, target, decision.fingerprint])
        if expected is not None:
            if expected != fingerprint or decision.review or backup.rollback_target(catalog) != target:
                raise ValueError("rollback_preview_changed")
            app.apply(root, catalog, decision, dt.datetime.now(dt.UTC), remote, identity, **options)
            app.report(root, "success", **decision.summary)
    except Exception:
        if expected is not None:
            app.report(root, "failed")
        raise
    return {
        "applied": expected is not None,
        "review": decision.review,
        "fingerprint": fingerprint,
        **decision.summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--adopt-legacy", action="store_true", help="Review old archives and rollback pairs")
    parser.add_argument("--legacy-revision", action="append", default=[], help="Reviewed old 12-hex commit")
    parser.add_argument("--apply", help="Exact fingerprint from the preview with the same options")
    args = parser.parse_args()
    os.umask(0o077)
    with (args.root / "private/backup.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = manage(args.root, args.apply, adopt=args.adopt_legacy, revisions=args.legacy_revision)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(
            "Rollback cleanup stopped. Check upgrade receipts, archives, images, backups and preview. "
            + type(error).__name__
        ) from None
