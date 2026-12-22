"""Perform the reviewed local-to-NAS cutover, retaining original files and rollback assets.

Run only after the matching PR checks pass. Both input archives require exact SHA-256.
"""

import argparse
import datetime as dt
import fcntl
import hashlib
import importlib.util
import json
import os
import pwd
import shutil
import subprocess
import tarfile
from pathlib import Path
from uuid import uuid4

ROOT = Path("/srv/knowledgecenter")
ENV = ROOT / "private/compose.env"
COMPOSE = ["docker", "compose", "--env-file", str(ENV), "-f", str(ROOT / "app/deploy/compose.yml")]
IMAGES = ["knowledgecenter/service:0.1.0", "knowledgecenter/worker:0.1.0"]


def run(arguments, **kwargs):
    return subprocess.run(arguments, check=True, capture_output=True, **kwargs)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(root):
    files, directories = {}, []
    for parent, dirs, names in os.walk(root, followlinks=False):
        for name in dirs + names:
            path = Path(parent) / name
            if path.is_symlink():
                raise RuntimeError("symlink_in_source_tree")
            relative = path.relative_to(root).as_posix()
            if path.is_dir():
                directories.append(relative)
            elif relative != ".kb-storage-id":
                if not path.is_file():
                    raise RuntimeError("non_regular_source_file")
                files[relative] = {"sha256": digest(path), "bytes": path.stat().st_size}
    return {"files": files, "directories": sorted(directories)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--images-sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    staging = (
        Path(os.environ["KC_STAGE_DIR"])
        if os.environ.get("KC_STAGE_DIR")
        else Path(pwd.getpwnam(os.environ["SUDO_USER"]).pw_dir) if os.environ.get("SUDO_USER") else Path.home()
    )
    source_archive = staging / "knowledgecenter-release.tar.gz"
    image_archive = staging / "kc-nas-application-amd64.tar"
    if digest(source_archive) != args.source_sha256 or digest(image_archive) != args.images_sha256:
        raise RuntimeError("release_archive_checksum_mismatch")
    env_before = ENV.read_bytes()
    if b"KB_STORAGE_MODE=nas" in env_before.splitlines():
        raise RuntimeError("already_cut_over_inspect_existing_report")
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    rollback = ROOT / "private" / ("nas-rollback-" + stamp)
    rollback.mkdir(mode=0o700)
    (rollback / "compose.env").write_bytes(env_before)
    stage = rollback / "new-app"
    stage.mkdir()
    stage.chmod(0o755)
    with tarfile.open(source_archive) as archive:
        allowed = {"pyproject.toml", "LICENSE", "uv.lock", "src", "alembic.ini", "migrations", "deploy",
                   "services", ".dockerignore", "web"}
        for item in archive.getmembers():
            path = Path(item.name)
            if (path.is_absolute() or ".." in path.parts or path.parts[0] not in allowed
                    or ".local" in path.parts or not (item.isfile() or item.isdir())):
                raise RuntimeError("unsafe_release_member")
        archive.extractall(stage, filter="data")
    spec = importlib.util.spec_from_file_location("nas_guard", stage / "src/knowledgecenter/storage_guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    metadata = json.loads((ROOT / "private/nas-storage.json").read_text())
    for name in ("source", "backup"):
        guard.require_nas_mount(ROOT / "nas" / name, metadata[name + "_identity"])
    source, target = ROOT / "source", ROOT / "nas/source"
    current = inventory(source)
    destination = inventory(target)
    if (set(destination["files"]) - set(current["files"])
            or set(destination["directories"]) - set(current["directories"])):
        raise RuntimeError("unexpected_existing_nas_content")
    for name, item in destination["files"].items():
        if item != current["files"][name]:
            raise RuntimeError("existing_nas_file_differs")
    old_images = {tag: run(["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                           text=True).stdout.strip() for tag in IMAGES}
    for tag, image in old_images.items():
        run(["docker", "tag", image, tag.split(":")[0] + ":nas-rollback-" + stamp])
    timer_active = subprocess.run(["systemctl", "is-active", "--quiet", "knowledgecenter-backup.timer"]).returncode == 0
    run(["systemctl", "stop", "knowledgecenter-backup.timer"])
    switched, stopped, unit_created = False, False, False
    report = {"status": "started", "rollback_directory": str(rollback), "old_images": old_images,
              "source_archive_sha256": args.source_sha256, "image_archive_sha256": args.images_sha256}
    report_path = ROOT / "reports/nas-cutover.json"
    try:
        # Existing maintenance jobs own the same lock. Finish them before taking a fresh checkpoint.
        run(["systemctl", "start", "knowledgecenter-backup.service"])
        print("Creating pre-migration full checkpoint.", flush=True)
        run(["python3", str(ROOT / "app/deploy/backup.py"), "--full"])
        checkpoint = json.loads((ROOT / "backups/status.json").read_text())
        if checkpoint.get("status") != "success" or checkpoint.get("kind") != "full":
            raise RuntimeError("pre_migration_checkpoint_failed")
        report["pre_migration_checkpoint"] = checkpoint["checkpoint_id"]
        with (ROOT / "private/backup.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            run(COMPOSE + ["stop", "kb-worker", "kb-service"])
            stopped = True
            current = inventory(source)
            guard.require_nas_mount(target, metadata["source_identity"])
            for directory in current["directories"]:
                (target / directory).mkdir(parents=True, exist_ok=True)
            for relative, expected in current["files"].items():
                destination = target / relative
                if destination.exists():
                    if digest(destination) != expected["sha256"]:
                        raise RuntimeError("nas_file_conflict")
                    continue
                partial = destination.with_name(".migration-" + uuid4().hex)
                try:
                    with (source / relative).open("rb") as incoming, partial.open("xb") as output:
                        shutil.copyfileobj(incoming, output)
                        output.flush()
                        os.fsync(output.fileno())
                    if digest(partial) != expected["sha256"]:
                        raise RuntimeError("migration_checksum_mismatch")
                    partial.rename(destination)
                finally:
                    partial.unlink(missing_ok=True)
            guard.require_nas_mount(target, metadata["source_identity"])
            if inventory(source) != current or inventory(target) != current:
                raise RuntimeError("migration_readback_failed")
            (rollback / "source-manifest.json").write_text(json.dumps(current, indent=2))
            print("Original files copied and verified; loading application images.", flush=True)
            run(["docker", "load", "-i", str(image_archive)])
            # Smoke-test the real CIFS bind with the exact new image before switching configuration.
            for tag in IMAGES:
                run(["docker", "run", "--rm", "--network", "none", "--read-only", "--pull", "never",
                     "-v", str(target) + ":/data/source:ro", "-e", "KB_STORAGE_MODE=nas",
                     "-e", "KB_SOURCE_ROOT=/data/source", "-e", "KB_SOURCE_STORAGE_ID=" + metadata["source_identity"],
                     tag, "python", "-c", "from knowledgecenter.knowledge import check_source; check_source()"])
            values = {"KB_STORAGE_MODE": "nas", "KB_SOURCE_DIRECTORY": str(target),
                      "KB_SOURCE_STORAGE_ID": metadata["source_identity"],
                      "KB_NAS_BACKUP_DIRECTORY": str(ROOT / "nas/backup"),
                      "KB_NAS_BACKUP_STORAGE_ID": metadata["backup_identity"]}
            lines = [line for line in env_before.decode().splitlines() if line.partition("=")[0] not in values]
            pending = ENV.with_suffix(".nas-next")
            pending.write_text("\n".join(lines + [key + "=" + value for key, value in values.items()]) + "\n")
            pending.chmod(0o600)
            (ROOT / "app").rename(rollback / "app")
            switched = True
            stage.rename(ROOT / "app")
            pending.replace(ENV)
            run(COMPOSE + ["up", "-d", "--no-deps", "--no-build", "--pull", "never",
                           "--wait", "--wait-timeout", "180", "kb-service", "kb-worker"])
            for component in ("kb-service", "kb-worker"):
                run(COMPOSE + ["exec", "-T", component, "python", "-c",
                               "from knowledgecenter.knowledge import check_source; check_source()"])
            stopped = False
        unit = Path("/etc/systemd/system/knowledgecenter-nas.service")
        if unit.exists():
            raise RuntimeError("unexpected_existing_activation_unit")
        shutil.copyfile(ROOT / "app/deploy/knowledgecenter-nas.service", unit)
        unit.chmod(0o644)
        unit_created = True
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "enable", "--now", "knowledgecenter-nas.service"])
        report.update(status="success", completed_at=dt.datetime.now(dt.UTC).isoformat(),
                      files_verified=len(current["files"]), bytes_verified=sum(x["bytes"] for x in current["files"].values()),
                      local_originals_preserved=True, boot_activation_verified=True,
                      current_images={tag: run(["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                                               text=True).stdout.strip() for tag in IMAGES})
    except BaseException as error:
        report.update(status="failed", error_type=type(error).__name__)
        if unit_created:
            run(["systemctl", "disable", "--now", "knowledgecenter-nas.service"])
            unit.unlink()
            run(["systemctl", "daemon-reload"])
        if switched:
            run(COMPOSE + ["stop", "kb-worker", "kb-service"])
            stopped = True
            if inventory(target) != current:
                report["rollback"] = "manual_required_new_nas_writes_preserved"
                raise RuntimeError("new_nas_writes_preserved_manual_recovery_required") from None
            (ROOT / "app").rename(rollback / "failed-app")
            (rollback / "app").rename(ROOT / "app")
            ENV.write_bytes(env_before)
        for tag, image in old_images.items():
            run(["docker", "tag", image, tag])
        if stopped:
            run(COMPOSE + ["up", "-d", "--no-deps", "--no-build", "--pull", "never",
                           "--wait", "--wait-timeout", "180", "kb-service", "kb-worker"])
        report["rollback"] = "local_pilot_restored"
        raise
    finally:
        report_path.write_text(json.dumps(report, indent=2))
        if timer_active:
            run(["systemctl", "start", "knowledgecenter-backup.timer"])
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
