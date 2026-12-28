"""Minimal privileged handoff from an offline current-data drill. No keys, paths, IDs or counts."""

import datetime as dt
import hashlib
import json
import os
import re
import stat

CHECKS = (
    "database_restored",
    "schema_matches",
    "postings_balanced",
    "index_opened",
    "old_authorizations_revoked",
    "backup_destinations_and_jobs_fenced",
    "embedding_binding_preserved_and_cloud_fenced",
    "vault_key_recovered_without_old_machine_key",
    "temporary_resources_removed",
)


def check_receipt(receipt):
    if (
        set(receipt) != {"format", "sha256", "completed_at", "schema", "major", "verified", "storage"}
        or receipt["format"] != "current-drill-v1"
        or not re.fullmatch("[0-9a-f]{64}", receipt["sha256"])
        or not re.fullmatch("[0-9]{4}", receipt["schema"])
        or type(receipt["major"]) is not int
        or receipt["major"] < 18
        or receipt["verified"] != list(CHECKS)
        or receipt["storage"] not in ("filesystem", "object")
        or dt.datetime.fromisoformat(receipt["completed_at"]).utcoffset() != dt.timedelta(0)
    ):
        raise ValueError("invalid_restore_receipt")


def checkpoint_hash(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("unsafe_drill_input")
        return hashlib.file_digest(stream, "sha256").hexdigest()


def issue(path, checkpoint, expected_hash, manifest, report):
    # The trust boundary is the administrator's authenticated transfer of this file.
    # Never issue for a synthetic/acceptance-state run, a failed cleanup or a major upgrade drill.
    if (
        report.get("status") != "success"
        or report.get("phase") != "complete"
        or report.get("environment") != "isolated-local"
        or report.get("vault_plaintext_accessed") is not False
        or any(report.get(k) is not True for k in CHECKS)
        or any(
            type(report.get(k)) is not int or report[k] < 0
            for k in ("libraries_verified", "originals_verified", "active_vectors_verified")
        )
        or manifest["kind"] != "full"
        or manifest["checkpoint_id"] != report["checkpoint_id"]
        or manifest["postgres_major"] != report["source_postgres_major"]
        or manifest["postgres_major"] != report["restored_postgres_major"]
        or manifest["storage_mode"] != report["storage_mode_in_checkpoint"]
        or checkpoint_hash(checkpoint) != expected_hash
    ):
        raise ValueError("incomplete_current_drill")
    receipt = dict(
        format="current-drill-v1",
        completed_at=dt.datetime.now(dt.UTC).isoformat(),
        sha256=expected_hash,
        major=manifest["postgres_major"],
        schema=manifest["schema_revision"],
        verified=list(CHECKS),
        storage=manifest["storage_mode"],
    )
    check_receipt(receipt)
    if path.parent.is_symlink() or path.parent.stat().st_mode & 0o077:
        raise ValueError("private_receipt_directory_required")
    with path.open("x") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump(receipt, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
