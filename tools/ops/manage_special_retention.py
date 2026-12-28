"""Review, enroll or resume special retention under the existing maintenance lock."""

import argparse
import fcntl
import importlib.util
import json
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, help="Trusted 0600 offline restore receipt on this host")
    parser.add_argument(
        "--defer", action="store_true", help="Register acceptance only. Retire on next successful rotation."
    )
    parser.add_argument(
        "--resume", action="store_true", help="Review only the outstanding portion of a stopped batch."
    )
    parser.add_argument("--apply", help="Fingerprint from a matching read-only preview")
    parser.add_argument(
        "--record-model", metavar="TAG", help="Record a completed and healthy model switch only"
    )
    args = parser.parse_args()
    if args.record_model is not None and any((args.receipt, args.defer, args.resume, args.apply is not None)):
        parser.error("Use --record-model separately from rotation")
    sys.dont_write_bytecode = True
    os.umask(0o077)
    root = args.root
    if root.resolve() != root or (root / "private").is_symlink():
        raise ValueError("invalid_project_path")
    with (root / "private/backup.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        spec = importlib.util.spec_from_file_location("host_backup", root / "app/deploy/backup.py")
        host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(host)
        if host.ROOT != root:
            raise ValueError("project_mismatch")
        from knowledgecenter import special_files, special_retention

        if args.record_model is not None:
            print(json.dumps(special_retention.record_model(host, args.record_model)))
            return
        receipt = None
        if args.receipt:
            if args.receipt.parent != root / "private" or args.receipt.stat().st_size > 4096:
                raise ValueError("private_receipt_required")
            receipt = special_files.record(args.receipt, private=True)
        result = special_retention.manage(
            host, expected=args.apply, receipt=receipt, defer=args.defer, resume=args.resume
        )
        print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(
            "Special cleanup stopped. Check restore, mounts, update receipts and preview. "
            + type(error).__name__
        ) from None
