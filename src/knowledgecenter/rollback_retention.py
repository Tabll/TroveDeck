"""Host-only source and application image rotation, always under the deployment/backup lock."""

import datetime as dt
import gzip
import hashlib
import json
import os
import re
import tarfile
from dataclasses import dataclass

from . import backup_retention as backups
from .rollback_images import DIGEST, LEGACY, ROLES, ROLLBACK, Images, label
from .storage_guard import require_nas_mount

ARCHIVE = re.compile(r"application-before-([0-9]{8}T[0-9]{6}Z)\.tar\.gz")
STATE = "private/rollback-retention.json"
REPORT = "backups/rollback-retention.json"


def report(root, status, **counts):
    backups.write_json(
        root / REPORT, dict(status=status, at=dt.datetime.now(dt.UTC).isoformat(), **counts), 0o644
    )


def archive(stamp):
    backups._upgrade_time(stamp)
    return f"application-before-{stamp}.tar.gz"


def _private(info):
    if info.st_mode & 0o077:
        raise ValueError("unsafe_rollback_permissions")
    return backups._identity(info)


def _source(path):
    """Hash the compressed bytes and read the archive including the gzip trailer. Never extract."""
    before = _private(path.lstat())
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if _private(os.fstat(stream.fileno())) != before:
            raise ValueError("archive_changed")
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        required = {"app/pyproject.toml", "app/uv.lock", "app/deploy/compose.yml"}
        code = False
        with gzip.GzipFile(fileobj=stream) as data:
            with tarfile.open(fileobj=data, mode="r|") as bundle:
                for entry in bundle:
                    if (
                        not (entry.isfile() or entry.isdir())
                        or not (entry.name == "app" or entry.name.startswith("app/"))
                        or ".." in entry.name.split("/")
                    ):
                        raise ValueError("unsafe_rollback_member")
                    if entry.isfile():
                        required.discard(entry.name)
                        code |= entry.name.startswith("app/src/knowledgecenter/") and entry.name.endswith(
                            ".py"
                        )
            while data.read(1024 * 1024):
                pass
        if required or not code or _private(os.fstat(stream.fileno())) != before:
            raise ValueError("incomplete_rollback_archive")
    return checksum, before


def _state(root):
    path = root / STATE
    if not os.path.lexists(path):
        return None
    _private(path.lstat())
    state = json.loads(path.read_bytes())
    if (
        state["version"] != 1
        or not isinstance(state["kept"], dict)
        or not 1 <= len(state["kept"]) <= backups.UPGRADE_LIMIT
        or set(state) != {"version", "kept", "retiring"}
    ):
        raise ValueError("invalid_rollback_catalog")
    for stamp in state["kept"]:
        backups._upgrade_time(stamp)
    return state


def _guard(root, catalog, remote, identity):
    if remote is not None:
        require_nas_mount(remote, identity)
        if remote.samefile(root / "backups") or catalog["nas"] not in (None, backups._hash(identity)):
            raise ValueError("wrong_rollback_destination")
    elif catalog["nas"] is not None:
        raise ValueError("missing_rollback_destination")


def _checkpoints(root, catalog, now, remote, identity, destructive):
    """Recheck both copies before changing the window. Hourly no-ops need only metadata."""
    _guard(root, catalog, remote, identity)
    local = root / "backups"
    present = backups.inventory(local) & catalog["files"].keys()
    names = set(catalog["pins"])
    if destructive:
        latest = max((n for n in present if n.startswith("full-")), default=None)
        if not latest or not -dt.timedelta(minutes=1) <= now - backups.timestamp(latest) <= dt.timedelta(
            hours=26
        ):
            raise ValueError("fresh_full_required")
        names.add(latest)
    result = []
    for directory in [local] + ([remote] if remote is not None else []):
        for name in sorted(names):
            file = directory / name
            info = backups._identity(file.lstat())
            if not info[2] or (destructive and backups.inspect_file(file) != (catalog["files"][name], info)):
                raise ValueError("rollback_checkpoint_changed")
            result.append((directory == remote, name, info))
    _guard(root, catalog, remote, identity)
    return result


@dataclass
class Plan:
    fingerprint: str
    kept: dict
    remove: dict
    signatures: dict
    images: Images
    summary: dict
    review: bool
    checks: list
    receipts: tuple
    prior: dict | None


def _verify_kit(kits, stamp, expected, journal=None):
    actual = kits.get(stamp)
    if journal is not None and stamp in journal["archives"] and actual:
        # Compare a partially retired pair to the receipt using only the IDs
        # durably recorded before Docker was invoked. Never fill a protected slot.
        actual = dict(actual)
        for role in ROLES:
            if actual[role] is None:
                actual[role] = journal["tags"].get(label(role, stamp))
    if actual != expected:
        raise ValueError("rollback_material_changed")


def _inventory(private, images, pending, now):
    signatures, kits, source = {}, {}, {}
    for path in private.iterdir():
        match = ARCHIVE.fullmatch(path.name)
        if not match:
            continue
        stamp = match[1]
        if backups._upgrade_time(stamp) > now + dt.timedelta(minutes=1):
            raise ValueError("future_archive")
        if stamp in pending:
            continue
        source[stamp], signatures[stamp] = _source(path)
        kits[stamp] = {
            "source": source[stamp],
            **{role: images.tags.get(label(role, stamp)) for role in ROLES},
        }
    return signatures, kits, source


def _protected(catalog, kits, records, previous, journal, adopt):
    window = catalog["upgrades"]
    for stamp, record in records.items():
        if stamp in window and (
            record["filename"] != window[stamp] or record["sha256"] != catalog["files"][window[stamp]]
        ):
            raise ValueError("rollback_receipt_changed")
        if "rollback" in record and (stamp in kits or stamp in window):
            _verify_kit(kits, stamp, record["rollback"], journal)
    for stamp, kit in previous.items():
        _verify_kit(kits, stamp, kit["rollback"])
        if kit["receipt"] != records.get(stamp):
            raise ValueError("rollback_receipt_changed")

    kept = {}
    review = False
    for stamp, name in window.items():
        if stamp not in kits or not all(DIGEST.fullmatch(kits[stamp][role] or "") for role in ROLES):
            raise ValueError("missing_rollback_kit")
        kept[stamp] = dict(
            rollback=kits[stamp], receipt=records.get(stamp), filename=name, sha256=catalog["files"][name]
        )
        if stamp in previous:
            if previous[stamp] != kept[stamp]:
                raise ValueError("protected_kit_changed")
        elif "rollback" not in records.get(stamp, {}) and not adopt:
            if previous:
                raise ValueError("unregistered_rollback_kit")
            review = True
    return kept, review


def _resume(journal, source, images, earliest, pending):
    """Accept missing items only from the exact interrupted batch, after a fresh manual preview."""
    remove = {"archives": {}, "tags": {}}
    if journal is None:
        return remove
    for stamp, signature in journal["archives"].items():
        backups._upgrade_time(stamp)
        if stamp >= earliest or stamp in pending:
            raise ValueError("unsafe_retirement_record")
        if stamp in source:
            if source[stamp] != signature:
                raise ValueError("retiring_archive_changed")
            remove["archives"][stamp] = signature
    for tag, image in journal["tags"].items():
        match = ROLLBACK.fullmatch(tag)
        if not LEGACY.fullmatch(tag) and (not match or match[2] not in journal["archives"]):
            raise ValueError("unsafe_retirement_record")
        if tag in images.tags:
            if images.tags[tag] != image:
                raise ValueError("retiring_tag_changed")
            remove["tags"][tag] = image
    return remove


def plan(root, catalog, now, remote=None, identity=None, *, adopt=False, revisions=(), automatic=False):
    """Use the encrypted backup window verbatim. Never select a slot by source mtime or Docker age."""
    private = root / "private"
    state = _state(root)
    if catalog["version"] != 2 or not catalog["upgrades"]:
        raise ValueError("upgrade_window_required")
    if private.is_symlink() or not private.is_dir() or private.stat().st_mode & 0o077:
        raise ValueError("invalid_private_directory")
    if (automatic and (adopt or revisions)) or (revisions and not adopt):
        raise ValueError("manual_review_required")
    if any(not re.fullmatch("[0-9a-f]{12}", rev) for rev in revisions):
        raise ValueError("invalid_legacy_revision")
    records, pending = backups._receipts(private, now)
    window = catalog["upgrades"]
    if set(sorted(set(records) | set(window))[-backups.UPGRADE_LIMIT :]) != set(window):
        raise ValueError("backup_rotation_required")
    if set(window) & set(pending) or set(window.values()) != set(catalog["pins"]):
        raise ValueError("invalid_upgrade_window")
    earliest = min(window)
    if backups._upgrade_time(max(window)) > now + dt.timedelta(minutes=1):
        raise ValueError("future_upgrade")
    previous = state["kept"] if state else {}
    journal = state["retiring"] if state else None
    if journal is not None and automatic:
        raise ValueError("interrupted_rollback_cleanup")
    if previous.keys() - window.keys() and (
        len(window) != backups.UPGRADE_LIMIT or max(previous.keys() - window.keys()) >= earliest
    ):
        raise ValueError("upgrade_window_regressed")

    images = Images.read()
    signatures, kits, source = _inventory(private, images, pending, now)
    tags = {tag: image for tag, image in images.tags.items() if ROLLBACK.fullmatch(tag)}
    kept, review = _protected(catalog, kits, records, previous, journal, adopt)
    remove = _resume(journal, source, images, earliest, pending)
    for tag in tags.keys() - remove["tags"].keys():
        stamp = ROLLBACK.fullmatch(tag)[2]
        if journal and stamp in journal["archives"]:
            raise ValueError("unrecorded_retiring_tag")
        if stamp not in kits and stamp not in pending:
            raise ValueError("orphan_rollback_tag")
    for stamp in kits.keys() - window.keys() - remove["archives"].keys():
        if stamp >= earliest or len(window) < backups.UPGRADE_LIMIT:
            raise ValueError("ambiguous_rollback_history")
        pair = {label(role, stamp): kits[stamp][role] for role in ROLES if kits[stamp][role]}
        bound = stamp in previous or "rollback" in records.get(stamp, {})
        if len(pair) != 2 and (pair or bound or stamp in records):
            raise ValueError("incomplete_retiring_pair")
        if not bound and not adopt:
            review = True
            continue
        remove["archives"][stamp] = source[stamp]
        remove["tags"].update(pair)
    if revisions:
        if len(window) < backups.UPGRADE_LIMIT:
            raise ValueError("incomplete_upgrade_window")
        for tag, image in images.tags.items():
            if (match := LEGACY.fullmatch(tag)) and match[2] in revisions:
                remove["tags"][tag] = image
    images.validate(remove["tags"])
    if journal and any(remove[k].keys() - journal[k].keys() for k in remove):
        raise ValueError("unexpected_retirement_candidates")
    if review:
        remove = {"archives": {}, "tags": {}}
    destructive = bool(any(remove.values()) or kept != previous or journal is not None or not automatic)
    checks = _checkpoints(root, catalog, now, remote, identity, destructive)
    summary = {
        "upgrades": len(kept),
        "archives_removed": len(remove["archives"]),
        "archive_bytes": sum(signatures[s][2] for s in remove["archives"]),
        "tags_removed": len(remove["tags"]),
        "legacy_tags": sum(bool(LEGACY.fullmatch(tag)) for tag in remove["tags"]),
        "pending": len(pending),
        "resume": journal is not None,
        "changed": kept != previous,
    }
    fingerprint = backups._hash(
        [
            state,
            kept,
            source,
            signatures,
            images.tags,
            records,
            pending,
            remove,
            checks,
            summary,
            review,
            catalog["nas"],
            backups._hash(identity),
            sorted(set(revisions)),
            adopt,
        ]
    )
    return Plan(
        fingerprint, kept, remove, signatures, images, summary, review, checks, (records, pending), state
    )


def _same_directory(fd, directory):
    if not os.path.samestat(os.fstat(fd), directory.lstat()):
        raise ValueError("rollback_directory_changed")


def apply(root, catalog, decision, now, remote=None, identity=None, **options):
    """Recompute after backup rotation or a manual preview, then verify every remaining identity."""
    if decision.review:
        raise ValueError("manual_review_required")
    if backups.read_catalog(root / "private/backup-retention.json") != catalog:
        raise ValueError("backup_catalog_changed")
    current = plan(root, catalog, now, remote, identity, **options)
    if current.fingerprint != decision.fingerprint:
        raise ValueError("rollback_preview_changed")
    private = root / "private"
    state = {"version": 1, "kept": current.kept, "retiring": None}
    todo = current.remove

    def guard(fd):
        _same_directory(fd, private)
        _guard(root, catalog, remote, identity)
        if backups.read_catalog(root / "private/backup-retention.json") != catalog:
            raise ValueError("backup_catalog_changed")
        if _state(root) != state:
            raise ValueError("rollback_catalog_changed")
        if backups._receipts(private, now) != current.receipts:
            raise ValueError("upgrade_receipts_changed")
        for stamp, signature in current.signatures.items():
            if _private(os.stat(archive(stamp), dir_fd=fd, follow_symlinks=False)) != signature:
                raise ValueError("rollback_archive_changed")
        for distant, name, signature in current.checks:
            directory = remote if distant else root / "backups"
            if backups._identity((directory / name).lstat()) != signature:
                raise ValueError("rollback_checkpoint_changed")

    with backups._directory(private) as fd:
        if _state(root) != current.prior or backups._receipts(private, now) != current.receipts:
            raise ValueError("rollback_catalog_changed")
        if any(todo.values()):
            state["retiring"] = (current.prior and current.prior["retiring"]) or todo
            backups.write_json(root / STATE, state)
            os.fsync(fd)
            pending = dict(todo["tags"])
            for tag in sorted(todo["tags"]):
                guard(fd)
                current.images.remove(tag, pending)
            if Images.read().tags != current.images.tags:
                raise ValueError("rollback_tag_removal_failed")
            for stamp in sorted(todo["archives"]):
                guard(fd)
                name = archive(stamp)
                if _private(os.stat(name, dir_fd=fd, follow_symlinks=False)) != current.signatures[stamp]:
                    raise ValueError("rollback_archive_changed")
                os.unlink(name, dir_fd=fd)
                del current.signatures[stamp]
            guard(fd)
            if Images.read().tags != current.images.tags or any(
                os.path.lexists(private / archive(s)) for s in todo["archives"]
            ):
                raise ValueError("rollback_cleanup_incomplete")
        _same_directory(fd, private)
        state["retiring"] = None
        backups.write_json(root / STATE, state)
        os.fsync(fd)
    return current.summary
