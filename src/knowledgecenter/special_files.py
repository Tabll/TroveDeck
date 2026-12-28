"""Exact, descriptor-relative retirement of inactive migration trees. No wildcard deletion."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from . import backup_retention as backups

DIRECTORY = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
MAX_RECORD = 64 * 1024 * 1024


def record(path, *, private=False):
    with os.fdopen(os.open(path, FILE), "rb") as stream:
        info = os.fstat(stream.fileno())
        signature = backups._identity(info)
        if (
            info.st_uid not in (0, os.geteuid())
            or info.st_mode & (0o077 if private else 0o022)
            or info.st_size > MAX_RECORD
        ):
            raise ValueError("unsafe_special_record")
        data = json.load(stream)
        if signature != backups._identity(os.fstat(stream.fileno())) or not isinstance(data, dict):
            raise ValueError("invalid_special_record")
        return data


def paths(root, kind, stamp):
    """Never interpret a path supplied in a receipt, JSON catalog or CLI as a deletion target."""
    backups._upgrade_time(stamp)
    private = root / "private"
    return {
        "database": {"pg17": root / "data/postgres", "export": private / ("dependencies-before-" + stamp)},
        "permissions": {"permissions": private / ("dependency-permissions-before-" + stamp)},
        "nas": {"source": root / "source", "cutover": private / ("nas-rollback-" + stamp)},
    }[kind]


def staging(root, slot, stamp):
    backups._upgrade_time(stamp)
    if slot not in ("pg17", "export", "permissions", "source", "cutover"):
        raise ValueError("invalid_retirement_slot")
    return root / "private" / (".retiring-" + slot + "-" + stamp)


def mounts():
    # st_dev and ismount() alone miss same-filesystem bind mounts.
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        yield Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4]))


def guard(root, trees, volumes):
    private = root / "private"
    if root.resolve() != root or private.is_symlink() or private.stat().st_mode & 0o077:
        raise ValueError("unsafe_project_root")
    kernel = set(mounts())
    for path in trees:
        if path.parent not in (root, private, root / "data") or path.parent.resolve() != path.parent:
            raise ValueError("unsafe_migration_parent")
        if path.is_symlink() or path.parent.stat().st_mode & 0o022:
            raise ValueError("unsafe_migration_directory")
        if any(m == path or path in m.parents for m in kernel):
            raise ValueError("migration_tree_mounted")
        if any(m == path or path in m.parents or m in path.parents for m in volumes):
            raise ValueError("migration_tree_referenced")


def _signature(info):
    if stat.S_ISDIR(info.st_mode):
        # Moving a directory or removing a child changes timestamps, never its inode.
        return [info.st_dev, info.st_ino, info.st_uid, info.st_mode]
    return [*backups._identity(info), info.st_uid, info.st_mode]


def _walk(fd, device, prefix, result, approved=None):
    """During removal, visit only actual child names returned by the open parent."""
    names = sorted(os.listdir(fd))
    for name in names:
        key = prefix + name
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if info.st_dev != device:
            raise ValueError("cross_device_migration")
        sig = _signature(info)
        if stat.S_ISDIR(info.st_mode):
            if approved is not None and approved.get(key) != sig:
                raise ValueError("unapproved_migration_directory")
            result[key] = sig
            child = os.open(name, DIRECTORY, dir_fd=fd)
            try:
                if _signature(os.fstat(child)) != sig:
                    raise ValueError("migration_directory_changed")
                _walk(child, device, key + "/", result, approved)
            finally:
                os.close(child)
            if approved is not None:
                if _signature(os.stat(name, dir_fd=fd, follow_symlinks=False)) != sig:
                    raise ValueError("migration_directory_changed")
                os.rmdir(name, dir_fd=fd)
        else:
            with os.fdopen(os.open(name, FILE, dir_fd=fd), "rb") as stream:
                if _signature(os.fstat(stream.fileno())) != sig:
                    raise ValueError("migration_file_changed")
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if _signature(os.fstat(stream.fileno())) != sig:
                    raise ValueError("migration_file_changed")
            result[key] = [*sig, digest]
            if approved is not None:
                if (
                    approved.get(key) != result[key]
                    or _signature(os.stat(name, dir_fd=fd, follow_symlinks=False)) != sig
                ):
                    raise ValueError("unapproved_migration_file")
                os.unlink(name, dir_fd=fd)
    if approved is None and names != sorted(os.listdir(fd)):
        raise ValueError("migration_inventory_changed")
    if approved is not None:
        os.fsync(fd)


def snapshot(path):
    with backups._directory(path) as fd:
        head = os.fstat(fd)
        result = {"": _signature(head)}
        _walk(fd, head.st_dev, "", result)
        if _signature(path.lstat()) != result[""]:
            raise ValueError("migration_directory_changed")
        return result


def size(tree):
    return sum(v[2] for v in tree.values() if len(v) == 8)


def move(source, stage, expected):
    with backups._directory(source.parent) as parent, backups._directory(stage.parent) as private:
        if (
            os.path.lexists(stage)
            or _signature(os.stat(source.name, dir_fd=parent, follow_symlinks=False)) != expected[""]
        ):
            raise ValueError("migration_stage_conflict")
        os.rename(source.name, stage.name, src_dir_fd=parent, dst_dir_fd=private)
        os.fsync(parent)
        os.fsync(private)
        if _signature(stage.lstat()) != expected[""]:
            raise ValueError("migration_stage_changed")


def remove(stage, expected):
    with backups._directory(stage.parent) as private, backups._directory(stage) as fd:
        if _signature(os.fstat(fd)) != expected[""]:
            raise ValueError("migration_stage_changed")
        result = {"": expected[""]}
        _walk(fd, os.fstat(fd).st_dev, "", result, expected)
        if (
            result != expected
            or _signature(os.stat(stage.name, dir_fd=private, follow_symlinks=False)) != expected[""]
        ):
            raise ValueError("migration_removal_incomplete")
        os.rmdir(stage.name, dir_fd=private)
        os.fsync(private)
