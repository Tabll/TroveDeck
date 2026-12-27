"""Host-only retention under backup.lock. No database, cloud or private key access."""

import datetime as dt
import hashlib
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .backup_copy import CHECKPOINT_NAME
from .storage_guard import require_nas_mount

LOCAL_LIMITS = {"database": 24, "full": 3}
DAILY = 7
WEEKLY = 4
STAMP = "%Y%m%dT%H%M%SZ"


def timestamp(name):
    if not CHECKPOINT_NAME.fullmatch(name) or not name.isascii():
        raise ValueError("invalid_checkpoint_name")
    return dt.datetime.strptime(name.split("-")[1], STAMP).replace(tzinfo=dt.UTC)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_json(path, value, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(json.dumps(value, sort_keys=True).encode())
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def report(root, status, **summary):
    write_json(
        root / "backups/retention.json",
        {"status": status, "at": dt.datetime.now(dt.UTC).isoformat(), **summary},
        0o644,
    )


def read_catalog(path):
    if not os.path.lexists(path):
        return {"version": 1, "files": {}, "pins": [], "nas": None}
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_nlink != 1:
        raise ValueError("unsafe_retention_catalog")
    data = json.loads(path.read_bytes())
    if (
        data["version"] != 1
        or not isinstance(data["pins"], list)
        or not set(data["pins"]) <= data["files"].keys()
        or any(not n.startswith("full-") for n in data["pins"])
        or (data["nas"] is not None and not re.fullmatch("[0-9a-f]{64}", data["nas"]))
    ):
        raise ValueError("invalid_retention_catalog")
    for name, value in data["files"].items():
        timestamp(name)
        if not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("invalid_retention_digest")
    return data


def _identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("unsafe_checkpoint")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect_file(path):
    """Validate KCB1 framing, never claim authentication without the offline key."""
    timestamp(path.name)
    before = _identity(path.lstat())
    checksum = hashlib.sha256()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if _identity(os.fstat(stream.fileno())) != before:
            raise ValueError("checkpoint_changed")

        def read(size):
            block = stream.read(size)
            if len(block) != size:
                raise ValueError("truncated_checkpoint")
            checksum.update(block)
            return block

        if read(76)[:4] != b"KCB1":
            raise ValueError("invalid_checkpoint_header")
        records = 0
        while True:
            tag = read(1)
            size = int.from_bytes(read(4), "big")
            if tag == b"F" and size == 56 and records:
                read(size)
                if stream.read(1):
                    raise ValueError("extra_checkpoint_data")
                break
            if tag != b"D" or not 16 < size <= 1024 * 1024 + 16:
                raise ValueError("invalid_checkpoint_record")
            read(size)
            records += 1
        if _identity(os.fstat(stream.fileno())) != before:
            raise ValueError("checkpoint_changed")
    return checksum.hexdigest(), before


def inventory(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("unsafe_backup_directory")
    return {p.name for p in directory.iterdir() if CHECKPOINT_NAME.fullmatch(p.name)}


def local_keep(names):
    keep = set()
    for kind, count in LOCAL_LIMITS.items():
        keep.update(sorted((n for n in names if n.startswith(kind + "-")), reverse=True)[:count])
    return keep


def nas_keep(names, today):
    keep = set(sorted(n for n in names if n.startswith("database-"))[-LOCAL_LIMITS["database"] :])
    # Fixed ISO weeks avoid a moving weekly window eating yesterday's only restore point.
    boundary = today - dt.timedelta(days=DAILY)
    monday = boundary - dt.timedelta(days=boundary.weekday())
    earliest = monday - dt.timedelta(weeks=WEEKLY - 1)
    periods = {}
    for name in sorted(n for n in names if n.startswith("full-")):
        day = timestamp(name).date()
        if day > boundary:
            periods[day] = name
        elif day >= earliest:
            periods[day.isocalendar()[:2]] = name
    return keep | set(periods.values())


def upgrade_pins(root, names):
    """Protect explicit upgrade receipts plus the last full before historical releases."""
    full = sorted(n for n in names if n.startswith("full-"))
    pins = set()
    private = root / "private"
    for archive in private.glob("application-before-*.tar.gz"):
        match = re.fullmatch(r"application-before-([0-9]{8}T[0-9]{6}Z)\.tar\.gz", archive.name)
        if match:
            before = dt.datetime.strptime(match[1], STAMP).replace(tzinfo=dt.UTC)
            if prior := next((n for n in reversed(full) if timestamp(n) <= before), None):
                pins.add(prior)
    for report in (root / "reports").glob("*.json"):
        if report.is_symlink() or not report.is_file():
            continue
        refs = re.findall(r"full-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.kcb", report.read_text())
        pins.update(n for n in refs if n in names)
    return pins


def protect_receipts(root, catalog):
    pins = set(catalog["pins"])
    for file in (root / "private").glob("application-before-*.checkpoint"):
        if file.is_symlink() or not file.is_file():
            raise ValueError("unsafe_upgrade_receipt")
        record = json.loads(file.read_bytes())
        name = record["filename"]
        if not name.startswith("full-") or not re.fullmatch("[0-9a-f]{64}", record["sha256"]):
            raise ValueError("invalid_upgrade_receipt")
        timestamp(name)
        if catalog["files"].setdefault(name, record["sha256"]) != record["sha256"]:
            raise ValueError("upgrade_digest_conflict")
        pins.add(name)
    catalog["pins"] = sorted(pins)


def enroll(root, remote, identity, catalog, jobs, legacy_before=None):
    """One-time, explicit adoption. Legacy items require a separately reviewed UTC cutoff."""
    require_nas_mount(remote, identity)
    if catalog["nas"] not in (None, _hash(identity)):
        raise ValueError("retention_destination_changed")
    files = catalog["files"]
    local = inventory(root / "backups")
    distant = inventory(remote)
    if not local <= distant or not jobs:
        raise ValueError("incomplete_backup_inventory")
    if legacy_before and legacy_before > min(timestamp(n) for n in jobs):
        raise ValueError("legacy_overlaps_managed_history")
    adopted = 0
    for name in sorted(distant):
        when = timestamp(name)
        legacy = name not in jobs and name not in files
        if legacy and (not legacy_before or when >= legacy_before or name in local):
            continue
        digest, info = inspect_file(remote / name)
        if legacy:
            if not -2 <= info[3] / 1e9 - when.timestamp() <= 86400:
                raise ValueError("unexpected_legacy_timestamp")
            adopted += 1
        if name in jobs and info[2] != jobs[name]:
            raise ValueError("checkpoint_size_mismatch")
        if files.setdefault(name, digest) != digest:
            raise ValueError("checkpoint_digest_mismatch")
        if name in local and inspect_file(root / "backups" / name)[0] != digest:
            raise ValueError("checkpoint_copy_mismatch")
    require_nas_mount(remote, identity)
    catalog["pins"] = sorted(set(catalog["pins"]) | upgrade_pins(root, files.keys() & distant))
    catalog["nas"] = _hash(identity)
    return adopted


@dataclass
class Plan:
    local: set[str]
    remote: set[str]
    summary: dict
    fingerprint: str


def plan(root, catalog, now, remote=None, identity=None, cloud_verified=None):
    """Only registered packages can earn a slot, displace another or be deleted."""
    protect_receipts(root, catalog)
    files, pins = catalog["files"], set(catalog["pins"])
    present = inventory(root / "backups")
    local = present & files.keys()
    remote_names = set()
    enabled = False
    if remote is not None:
        require_nas_mount(remote, identity)
        if remote.samefile(root / "backups"):
            raise ValueError("duplicate_backup_destination")
        if catalog["nas"] is not None and catalog["nas"] != _hash(identity):
            raise ValueError("retention_destination_changed")
        enabled = catalog["nas"] is not None
        remote_names = inventory(remote)
        if not local <= remote_names or (enabled and not pins <= remote_names):
            raise ValueError("missing_checkpoint_copy")
    distant = remote_names & files.keys()
    if any(timestamp(n) > now + dt.timedelta(minutes=1) for n in present | distant):
        raise ValueError("future_checkpoint")
    keep = local_keep(local) | pins
    remove = local - keep
    if cloud_verified is not None:
        remove &= set(cloud_verified)
    prune = distant - nas_keep(distant, now.date()) - (local - remove) - pins if enabled else set()
    # Do not thin history on an incomplete restore, stale destination or clock jump.
    latest = max((n for n in local if n.startswith("full-")), default=None)
    if (remove or prune) and (not latest or now - timestamp(latest) > dt.timedelta(hours=26)):
        raise ValueError("fresh_full_required")
    remaining = local - remove
    retained = distant - prune
    summary = {
        "server_removed": len(remove),
        "nas_removed": len(prune),
        "server_database": sum(n.startswith("database-") for n in remaining),
        "server_full": sum(n.startswith("full-") for n in remaining),
        "nas_database": sum(n.startswith("database-") for n in retained),
        "nas_full": sum(n.startswith("full-") for n in retained),
        "server_protected": len(pins & local),
        "nas_protected": len(pins & distant),
        "nas_enabled": enabled,
        "unmanaged": len(present - local) + len(remote_names - distant),
    }
    fingerprint = _hash(
        [
            catalog,
            sorted(present),
            sorted(remote_names),
            sorted(remove),
            sorted(prune),
            now.date().isoformat(),
            summary,
        ]
    )
    return Plan(remove, prune, summary, fingerprint)


@contextmanager
def _directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd
    finally:
        os.close(fd)


def apply(root, catalog, decision, remote=None, identity=None):
    """Validate the complete batch before deleting. Check file identity again at unlink."""
    local = root / "backups"
    path = root / "private/backup-retention.json"
    files = catalog["files"]
    if decision.local or decision.remote:
        present = inventory(local) & files.keys()
        full = max(n for n in present if n.startswith("full-"))
        verify = decision.local | {full} | (present & set(catalog["pins"]))
        checks = [(local, verify, decision.local)]
        if remote is not None:
            require_nas_mount(remote, identity)
            protected = set(catalog["pins"]) if catalog["nas"] else set()
            checks.append((remote, verify | decision.remote | protected, decision.remote))
        elif decision.remote:
            raise ValueError("missing_nas")
        identities = {}
        for directory, names, _ in checks:
            for name in names:
                digest, signature = inspect_file(directory / name)
                if digest != files[name]:
                    raise ValueError("checkpoint_digest_mismatch")
                identities[directory, name] = signature
        write_json(path, catalog)
        for directory, _, remove in checks:
            with _directory(directory) as fd:
                for name in sorted(remove):
                    if remote is not None:
                        require_nas_mount(remote, identity)
                    if not os.path.samestat(os.fstat(fd), directory.lstat()):
                        raise ValueError("directory_changed")
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if _identity(info) != identities[directory, name]:
                        raise ValueError("checkpoint_changed")
                    os.unlink(name, dir_fd=fd)
        if remote is not None:
            require_nas_mount(remote, identity)
        for name in decision.remote | (decision.local if remote is None and not catalog["nas"] else set()):
            files.pop(name)
    write_json(path, catalog)


def rotate(root, name, mode, config, cloud_verified=None):
    """Called after the successful finish commit, still under the maintenance lock."""
    catalog = read_catalog(root / "private/backup-retention.json")
    digest, _ = inspect_file(root / "backups" / name)
    if catalog["files"].setdefault(name, digest) != digest:
        raise ValueError("checkpoint_digest_mismatch")
    remote = identity = None
    if mode == "nas":
        remote = Path(config["KB_NAS_BACKUP_DIRECTORY"])
        identity = config["KB_NAS_BACKUP_STORAGE_ID"]
        require_nas_mount(remote, identity)
        if inspect_file(remote / name)[0] != digest:
            raise ValueError("checkpoint_copy_mismatch")
    elif mode != "local" and (mode != "object" or cloud_verified is None):
        raise ValueError("missing_cloud_verification")
    write_json(root / "private/backup-retention.json", catalog)
    decision = plan(root, catalog, dt.datetime.now(dt.UTC), remote, identity, cloud_verified)
    apply(root, catalog, decision, remote, identity)
    return decision.summary
