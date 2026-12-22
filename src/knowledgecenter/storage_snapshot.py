"""Offline original export for full encrypted checkpoints, with writers stopped.

Run inside the service's one-shot container so object credentials never leave its
vault role. Output is a new private staging directory, never the live source.
"""

import argparse
import json
import os
import shutil
from pathlib import Path

from sqlalchemy import select

from .common import Problem
from .db import transaction
from .models import Document, Library
from .object_store import sha
from .storage import current, fence, library_key
from .storage_migrations import inventory


def export(destination):
    destination = Path(destination)
    if not destination.is_absolute() or destination.exists() or destination.is_symlink():
        raise Problem("snapshot_destination_exists", "备份暂存目录必须是新的绝对路径", 409)
    with transaction() as db:
        binding = fence(db, exclusive=True)
        store = current(db)
        entries = inventory(db, store)
        total = sum(entries.values())
        if shutil.disk_usage(destination.parent).free < total + 1024**3:
            raise Problem("snapshot_disk_space", "原件备份暂存空间不足", 503)
        destination.mkdir(mode=0o700)
        expected = {}
        for doc in db.scalars(select(Document)):
            if not doc.deleted_at or doc.trashed_at:
                expected[library_key(db.get(Library, doc.library_id), doc.source_path)] = doc.content_hash
        for key, size in entries.items():
            raw = store.read(key)
            checksum = expected.get(key) or (key.split("/")[-2] if "/.versions/" in key else None)
            if len(raw) != size or (checksum and sha(raw) != checksum):
                raise Problem("snapshot_integrity", "备份原件摘要不匹配", 503)
            path = destination / key
            if not path.resolve().is_relative_to(destination.resolve()):
                raise Problem("invalid_path", "备份路径越界")
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with path.open("xb") as output:
                os.chmod(path, 0o600)
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
        if inventory(db, store) != entries:
            raise Problem("snapshot_source_changed", "备份期间原件清单变化", 503)
        return {
            "storage_mode": "object" if binding.connection_id else "filesystem",
            "files": len(entries),
            "bytes": total,
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(export(args.destination)))
    except Exception as error:
        print(
            json.dumps(
                {"status": "failed", "code": error.code if isinstance(error, Problem) else "snapshot_failed"}
            )
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
