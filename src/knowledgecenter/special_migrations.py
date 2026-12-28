"""Admission gates for the specific PostgreSQL 17 → 18 and local → NAS installers."""

import datetime as dt
import os
from pathlib import Path

from . import backup_retention as backups
from . import special_files as files
from .backup_copy import digest
from .restore_receipt import check_receipt
from .storage_guard import require_nas_mount

DAYS = 30
RULES = {
    "database": ("dependency-upgrade.json", "dependencies-before-", "stage", "finished_at"),
    "permissions": (
        "dependency-permissions-update.json",
        "dependency-permissions-before-",
        "stage",
        "completed_at",
    ),
    "nas": ("nas-cutover.json", "nas-rollback-", "rollback_directory", "completed_at"),
}
APP_ENTRIES = {
    "src",
    "services",
    "deploy",
    "pyproject.toml",
    "migrations",
    "LICENSE",
    "alembic.ini",
    "web",
    "uv.lock",
    ".dockerignore",
}
PG_ENTRIES = set(
    """
PG_VERSION base global pg_commit_ts pg_dynshmem pg_logical pg_multixact pg_notify pg_replslot
pg_serial pg_snapshots pg_stat pg_stat_tmp pg_subtrans pg_tblspc pg_twophase pg_wal pg_xact
pg_hba.conf pg_ident.conf postgresql.auto.conf postgresql.conf postmaster.opts
""".split()
)


def events(root, retired, now):
    results = {}
    for kind, (name, prefix, path_key, time_key) in RULES.items():
        path = root / "reports" / name
        dirs = set((root / "private").glob(prefix + "*"))
        if not os.path.lexists(path):
            if dirs or kind in retired:
                raise ValueError("missing_migration_record")
            continue
        record = files.record(path)
        stamp = Path(record[path_key]).name.removeprefix(prefix)
        directory = root / "private" / (prefix + stamp)
        start = backups._upgrade_time(stamp)
        at = dt.datetime.fromisoformat(record[time_key])
        if (
            record.get("status") != "success"
            or record[path_key] != str(directory)
            or dirs - {directory}
            or not start <= at <= now
        ):
            raise ValueError("invalid_migration_record")
        if kind == "database" and (
            record["phase"] != "complete"
            or record["writers_started"] is not True
            or record["data_and_permissions_identical"] is not True
            or not record["postgres_version"].startswith("18.")
        ):
            raise ValueError("unconfirmed_database_upgrade")
        if kind == "nas" and (
            record["boot_activation_verified"] is not True or record["local_originals_preserved"] is not True
        ):
            raise ValueError("unconfirmed_nas_cutover")
        event = dict(stamp=stamp, at=at.isoformat(), record=backups._hash(record))
        if kind in retired:
            if retired[kind]["event"] != event or any(
                os.path.lexists(q) for q in files.paths(root, kind, stamp).values()
            ):
                raise ValueError("retired_migration_changed")
        else:
            results[kind] = event
    return results


def qualified(event, facts, now):
    completed = dt.datetime.fromisoformat(event["at"])
    dates = set()
    for value in facts["days"]:
        day = dt.datetime.fromisoformat(value).astimezone(dt.UTC)
        if day > now + dt.timedelta(minutes=1):
            raise ValueError("future_backup_job")
        if day >= completed:
            dates.add(day.date())
    return now - completed >= dt.timedelta(days=DAYS) and len(dates) >= DAYS


def verify_backup(root, host, config, facts, now, receipt=None):
    """Require the latest successful full job, registered ciphertext and its live destination."""
    catalog = backups.read_catalog(root / "private/backup-retention.json")
    local = root / "backups"
    name = facts["full"]
    latest = max((n for n in backups.inventory(local) if n.startswith("full-")), default=None)
    at = backups.timestamp(name)
    completed = dt.datetime.fromisoformat(facts["completed"])
    if (
        latest != name
        or not at <= completed <= now
        or now - at > dt.timedelta(hours=26)
        or catalog["version"] != 2
        or name not in catalog["files"]
    ):
        raise ValueError("fresh_registered_full_required")
    sha = catalog["files"][name]
    if receipt is not None:
        check_receipt(receipt)
        if (
            receipt["sha256"] != sha
            or receipt["major"] != facts["major"]
            or receipt["schema"] != facts["schema"]
            or receipt["storage"] != ("filesystem" if facts["filesystem"] else "object")
            or not completed
            <= dt.datetime.fromisoformat(receipt["completed_at"])
            <= now + dt.timedelta(minutes=1)
        ):
            raise ValueError("restore_does_not_match_current_full")
    if backups.inspect_file(local / name)[0] != sha:
        raise ValueError("changed_local_checkpoint")
    if facts["destination"] == "nas":
        nas = Path(config["KB_NAS_BACKUP_DIRECTORY"])
        identity = config["KB_NAS_BACKUP_STORAGE_ID"]
        require_nas_mount(nas, identity)
        if (
            nas.samefile(local)
            or catalog["nas"] != backups._hash(identity)
            or backups.inspect_file(nas / name)[0] != sha
        ):
            raise ValueError("wrong_nas_or_checkpoint")
        require_nas_mount(nas, identity)
    elif catalog["nas"] is not None:
        raise ValueError("nas_missing")
    elif facts["destination"] == "object":
        dest = host.runner("rollback-target", "--checkpoint", name)["destination"]
        if dest["mode"] != "object" or dest["version"] != facts["version"]:
            raise ValueError("object_binding_changed")
    elif facts["destination"] != "local":
        raise ValueError("unknown_backup_target")
    return sha


def _source(config, tree, manifest, report):
    entries = manifest["files"]
    listed = {k: v for k, v in tree.items() if len(v) == 8}
    dirs = {k for k, v in tree.items() if k and len(v) == 4}
    if (
        dirs != set(manifest["directories"])
        or set(listed) != set(entries)
        or report["files_verified"] != len(listed)
        or report["bytes_verified"] != files.size(tree)
    ):
        raise ValueError("local_originals_changed")
    if any(entries[name] != {"bytes": info[2], "sha256": info[-1]} for name, info in listed.items()):
        raise ValueError("local_originals_changed")
    check_remote(config, tree)


def check_remote(config, tree):
    source = Path(config["KB_SOURCE_DIRECTORY"])
    require_nas_mount(source, config["KB_SOURCE_STORAGE_ID"])
    for name, info in tree.items():
        if len(info) != 8:
            continue
        target = source / name
        if (
            not target.is_relative_to(source)
            or target.resolve() != target
            or not target.is_file()
            or target.stat().st_size != info[2]
            or digest(target) != info[-1]
        ):
            raise ValueError("unique_or_changed_local_original")
    require_nas_mount(source, config["KB_SOURCE_STORAGE_ID"])


def inspect_group(root, kind, event, trees, config):
    """Only before initial retirement. On interruption use the durable exact inventory instead."""
    record = files.record(root / "reports" / RULES[kind][0])
    if backups._hash(record) != event["record"]:
        raise ValueError("migration_receipt_changed")
    paths = files.paths(root, kind, event["stamp"])
    limit = dt.datetime.fromisoformat(event["at"]).timestamp() + 2
    for slot in paths:
        if any(max(v[3], v[4]) / 1e9 > limit for v in trees[slot].values() if len(v) == 8):
            raise ValueError("post_migration_writes")
    if kind == "nas":
        cutover = paths["cutover"]
        app = trees["cutover"]
        if (
            {p.name for p in cutover.iterdir()} != {"app", "source-manifest.json", "compose.env"}
            or not {p.name for p in (cutover / "app").iterdir()} <= APP_ENTRIES
            or not {"app/pyproject.toml", "app/deploy/compose.yml"} <= app.keys()
            or (cutover / "compose.env").stat().st_mode & 0o077
        ):
            raise ValueError("unexpected_nas_material")
        _source(config, trees["source"], files.record(cutover / "source-manifest.json", private=True), record)
        return
    folder = paths["export" if kind == "database" else "permissions"]
    names = {"report.json", "app.tar.gz"}
    if kind == "database":
        names |= {"fingerprint-before.json", "fingerprint-after.json", "postgres.dump", "roles.sql"}
        pg = paths["pg17"]
        if (
            not {p.name for p in pg.iterdir()} <= PG_ENTRIES
            or (pg / "PG_VERSION").read_text().strip() != "17"
            or not (pg / "global/pg_control").is_file()
            or digest(folder / "fingerprint-before.json") != digest(folder / "fingerprint-after.json")
        ):
            raise ValueError("unexpected_old_database")
    if (
        {p.name for p in folder.iterdir()} != names
        or files.record(folder / "report.json", private=True) != record
        or any(not p.is_file() or p.stat().st_mode & 0o077 or not p.stat().st_size for p in folder.iterdir())
    ):
        raise ValueError("unexpected_upgrade_material")


def bound_tags(root, events, inventory, model):
    result = {}
    for kind, event in events.items():
        if kind == "permissions":
            continue
        record = files.record(root / "reports" / RULES[kind][0])
        prefix = "nas-rollback-" if kind == "nas" else "before-"
        expected = record.get("old_images", {})
        for role in ("service", "worker", "models"):
            repo = "knowledgecenter/" + role
            label = repo + ":" + prefix + event["stamp"]
            if label not in inventory.tags:
                continue
            image = inventory.tags[label]
            if expected.get(repo + ":0.1.0") != image or (role == "models" and not model):
                raise ValueError("unbound_special_image")
            result[label] = image
    return result
