#!/usr/bin/env python3
"""Root-owned queue consumer. Hourly SQL, daily full, and explicit admin requests."""

import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

# The host uses the same dependency-free storage checks as the application.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from knowledgecenter import backup_retention, rollback_retention, special_retention
from knowledgecenter.backup_copy import CHECKPOINT_NAME, publish_checkpoints

ROOT = Path("/srv/knowledgecenter")
BACKUPS = ROOT / "backups"
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    str(ROOT / "private/compose.env"),
    "-f",
    str(ROOT / "app/deploy/compose.yml"),
]


def run(args, **kwargs):
    return subprocess.run(args, check=True, stderr=subprocess.PIPE, **kwargs)


def qdrant_container_image():
    # An application-only update can change the Compose tag without recreating
    # Qdrant. Read only the actual container's image fields, even when stopped.
    identity = run(COMPOSE + ["ps", "--all", "--quiet", "qdrant"], stdout=subprocess.PIPE).stdout.strip()
    if not re.fullmatch(rb"[0-9a-f]{12,64}", identity):
        raise RuntimeError("ambiguous_qdrant_container")
    image = run(
        ["docker", "container", "inspect", "--format", "{{.Config.Image}} {{.Image}}", identity.decode()],
        stdout=subprocess.PIPE,
    ).stdout.decode().strip()
    if not re.fullmatch(r"qdrant/qdrant:v\d+\.\d+\.\d+ sha256:[0-9a-f]{64}", image):
        raise RuntimeError("invalid_qdrant_container_image")
    tag, digest = image.split()
    return {tag: digest}


def record_status(status):
    backup_retention.write_json(BACKUPS / "status.json", status, 0o644)


def heartbeat():
    backup_retention.write_json(
        BACKUPS / "heartbeat.json", {"at": dt.datetime.now(dt.UTC).isoformat()}, 0o644
    )


def retain(target, mode, storage, cloud_verified):
    # All rotations run after finish, under backup.lock. Validate the new application
    # window before releasing the old encrypted checkpoints. Never infer legacy consent.
    app = rollback_retention
    managed = (os.path.lexists(ROOT / app.STATE) or os.path.lexists(ROOT / app.REPORT)
               or any((ROOT / "private").glob("application-before-*.checkpoint")))
    planned = None
    special = special_retention.enabled(ROOT)

    def preflight(catalog, now, remote, identity):
        nonlocal planned
        if catalog["version"] == 1 and not os.path.lexists(ROOT / app.STATE):
            return
        decision = app.plan(ROOT, catalog, now, remote, identity, automatic=True)
        if not decision.review:
            if mode == "object" and (any(decision.remove.values()) or decision.summary["changed"]):
                if rollback_target(catalog)["mode"] != mode:
                    raise ValueError("backup_target_changed")
            planned = catalog, decision, remote, identity

    try:
        if managed:
            app.report(ROOT, "running")
        options = {"before_apply": preflight} if managed else {}
        summary = backup_retention.rotate(ROOT, target.name, mode, storage, cloud_verified, **options)
    except Exception:
        backup_retention.report(ROOT, "failed")
        if managed:
            app.report(ROOT, "failed")
        print("backup_retention_failed", file=sys.stderr)
        raise SystemExit(1) from None
    backup_retention.report(ROOT, "success", rollback_required=managed, special_required=special, **summary)
    if managed:
        try:
            if planned is None:
                app.report(ROOT, "review")
            else:
                catalog, decision, remote, identity = planned
                counts = app.apply(ROOT, catalog, decision, dt.datetime.now(dt.UTC), remote, identity, automatic=True)
                app.report(ROOT, "success", **counts)
        except Exception:
            app.report(ROOT, "failed")
            print("rollback_retention_failed", file=sys.stderr)
            raise SystemExit(1) from None

    if special:
        host = SimpleNamespace(
            ROOT=ROOT, COMPOSE=COMPOSE, storage_configuration=storage_configuration, runner=runner
        )
        try:
            special_retention.manage(host, automatic=True)
        except Exception:
            print("special_retention_failed", file=sys.stderr)
            raise SystemExit(1) from None


def rollback_target(catalog):
    return runner("rollback-target", "--checkpoint", ",".join(catalog["pins"]))["destination"]


def resume_services():
    run(
        COMPOSE + ["start", "--wait", "--wait-timeout", "180", "qdrant", "kb-service", "kb-worker"],
        stdout=subprocess.DEVNULL,
    )


def storage_configuration():
    values = {
        "KB_STORAGE_MODE": "local-pilot",
        "KB_SOURCE_DIRECTORY": str(ROOT / "source"),
        "KB_SOURCE_STORAGE_ID": "",
        "KB_NAS_BACKUP_DIRECTORY": "",
        "KB_NAS_BACKUP_STORAGE_ID": "",
    }
    environment = ROOT / "private/compose.env"
    if environment.exists():
        for line in environment.read_text().splitlines():
            key, _, value = line.partition("=")
            if key in values:
                values[key] = value
    return values


class RunnerFailure(RuntimeError):
    def __init__(self, code):
        self.code = code


def cleanup_helpers():
    # Only this project's labelled backup helpers; never a global container prune.
    output = run(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=knowledgecenter",
        "--filter", "label=io.knowledgecenter.backup-helper=true"], stdout=subprocess.PIPE).stdout.decode()
    ids = output.split()
    if ids:
        if any(len(value) < 12 or any(c not in "0123456789abcdef" for c in value) for value in ids):
            raise RuntimeError("invalid_backup_helper_identity")
        run(["docker", "rm", "-f", *ids], stdout=subprocess.DEVNULL)


def run_helper(arguments, volumes=()):
    name = "kc-backup-helper-" + uuid4().hex
    try:
        return run(COMPOSE + ["run", "--rm", "--no-deps", "-T", "--user", "0",
            "--name", name, "--label", "io.knowledgecenter.backup-helper=true", *volumes,
            "kb-service", "python", "-m", *arguments], stdout=subprocess.PIPE)
    finally:
        # A terminated compose client can leave its one-shot container running.
        # Kill only this invocation before releasing the host maintenance lock.
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def runner(command, *arguments):
    try:
        response = run_helper(["knowledgecenter.backup_runner", command, *arguments])
        return json.loads(response.stdout)
    except subprocess.CalledProcessError as error:
        try:
            code = json.loads(error.stdout)["error_code"]
        except (ValueError, KeyError, TypeError):
            code = "backup_runner_failed"
        # CLI outputs only fixed application error codes, never provider error bodies.
        raise RunnerFailure(code if isinstance(code, str) and code.isidentifier() else "backup_runner_failed") from None


def publish(destination, storage, job_id, filename=None):
    if destination["mode"] == "object":
        return runner("publish", "--job-id", job_id, *(["--checkpoint", filename] if filename else []))
    if destination["mode"] == "nas":
        if not storage["KB_NAS_BACKUP_DIRECTORY"] or not storage["KB_NAS_BACKUP_STORAGE_ID"]:
            raise RunnerFailure("nas_backup_not_configured")
        return publish_checkpoints(BACKUPS, Path(storage["KB_NAS_BACKUP_DIRECTORY"]), storage["KB_NAS_BACKUP_STORAGE_ID"])
    return {"status": "local_only"}


def main():
    def interrupted(signum, frame):
        raise RuntimeError("backup_interrupted")

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    BACKUPS.mkdir(mode=0o750, exist_ok=True)
    with (ROOT / "private/backup.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        cleanup_helpers()
        timestamp = dt.datetime.now(dt.UTC)
        arguments = [flag for flag in ["--full", "--scheduled"] if flag in sys.argv]
        if not any(CHECKPOINT_NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()
                   for p in BACKUPS.glob("full-*.kcb")):
            arguments.append("--initial-full")
        job = runner("claim", *arguments)["job"]
        if "--scheduled" in arguments:
            heartbeat()
            # Holding the same lock proves the installer is no longer running.
            # Even an idle poll must surface a crashed update before the next dump.
            try:
                backup_retention._receipts(ROOT / "private", dt.datetime.now(dt.UTC))
            except Exception:
                rollback_retention.report(ROOT, "failed")
        if not job:
            return
        full = job["kind"] == "full"
        destination = job["destination"]
        base_status = {"job_id": job["id"], "destination": destination}
        checkpoint = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + str(uuid4())[:8]
        kind = job["kind"]
        target = BACKUPS / (kind + "-" + checkpoint + ".kcb")
        pending = target.with_suffix(".partial")
        stopped = False
        nas = False
        completed = False
        try:
            storage = storage_configuration()
            nas = destination["mode"] == "nas"
            if kind == "sync":
                copied = publish(destination, storage, job["id"])
                record_status({**base_status, "status": "success", "kind": "sync", "copy": copied,
                    "completed_at": dt.datetime.now(dt.UTC).isoformat()})
                return
            source_directory = Path(storage["KB_SOURCE_DIRECTORY"])
            if nas and (not storage["KB_NAS_BACKUP_DIRECTORY"] or not storage["KB_NAS_BACKUP_STORAGE_ID"]):
                raise RuntimeError("nas_backup_not_configured")
            if full:
                if not source_directory.is_absolute() or source_directory.name != "source":
                    raise RuntimeError("invalid_source_directory")
            with tempfile.TemporaryDirectory(prefix=".backup-", dir=ROOT) as directory:
                stage = Path(directory)
                if full:
                    # All project writers are quiesced. No unrelated containers are touched.
                    stopped = True
                    run(COMPOSE + ["stop", "kb-worker", "kb-service", "qdrant"], stdout=subprocess.DEVNULL)
                    # Use the current database binding, including OSS/S3, and export
                    # a portable source tree. Credentials stay inside the service.
                    snapshot = run_helper([
                        "knowledgecenter.storage_snapshot",
                        "--destination", "/snapshot/source",
                    ], ["-v", str(stage) + ":/snapshot"])
                    snapshot_info = json.loads(snapshot.stdout)
                    source_directory = stage / "source"
                with (stage / "postgres.dump").open("wb") as output:
                    os.chmod(stage / "postgres.dump", 0o600)
                    run(
                        [
                            "docker",
                            "exec",
                            "knowledgecenter-postgres-1",
                            "pg_dump",
                            "-U",
                            "kc_owner",
                            "-d",
                            "knowledgecenter",
                            "-Fc",
                            "--no-owner",
                            "--no-acl",
                        ],
                        stdout=output,
                    )
                index_config = {
                    "KB_COLLECTION": "kb_chunks_bgem3_v1",
                    "KB_EMBEDDING_REVISION": "5617a9f61b028005a4858fdac845db406aefb181",
                }
                for line in (ROOT / "private/compose.env").read_text().splitlines():
                    key, _, value = line.partition("=")
                    if key in index_config:
                        index_config[key] = value
                embedding_config = json.loads(run_helper(["knowledgecenter.embedding_snapshot"]).stdout)
                with (stage / "postgres.dump").open("rb") as dump:
                    dump_hash = hashlib.file_digest(dump, "sha256").hexdigest()
                manifest = {
                    "format": 1,
                    "checkpoint_id": checkpoint,
                    "kind": kind,
                    "created_at": timestamp.isoformat(),
                    "storage_mode": snapshot_info["storage_mode"] if full else storage["KB_STORAGE_MODE"],
                    "model_revision": embedding_config["revision"],
                    "collection": embedding_config["collection"],
                    "embedding": embedding_config,
                    "local_model_revision": index_config["KB_EMBEDDING_REVISION"],
                    "machine_key_included": False,
                    "restore_requires": ["backup private key", "vault recovery material"],
                    "postgres_dump_sha256": dump_hash,
                    "schema_revision": run(
                        [
                            "docker",
                            "exec",
                            "knowledgecenter-postgres-1",
                            "psql",
                            "-U",
                            "kc_owner",
                            "-d",
                            "knowledgecenter",
                            "-Atc",
                            "SELECT version_num FROM alembic_version",
                        ],
                        stdout=subprocess.PIPE,
                    )
                    .stdout.decode()
                    .strip(),
                    "postgres_major": int(run(
                        ["docker", "exec", "knowledgecenter-postgres-1", "psql", "-U", "kc_owner",
                         "-d", "knowledgecenter", "-Atc", "SHOW server_version_num"],
                        stdout=subprocess.PIPE,
                    ).stdout.strip()) // 10000,
                    "images": qdrant_container_image() if full else {},
                }
                for tag in [
                    "knowledgecenter/service:0.1.0",
                    "knowledgecenter/worker:0.1.0",
                    "knowledgecenter/models:0.1.0",
                    "postgres:18.6-alpine",
                ]:
                    manifest["images"][tag] = (
                        run(
                            ["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                            stdout=subprocess.PIPE,
                        )
                        .stdout.decode()
                        .strip()
                    )
                for name in ["uv.lock", "web/package-lock.json", "services/models/constraints.txt"]:
                    with (ROOT / "app" / name).open("rb") as source:
                        manifest[name + "_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
                (stage / "manifest.json").write_text(json.dumps(manifest, indent=2))
                shutil.copyfile(ROOT / "app/deploy/compose.yml", stage / "compose.yml")
                tar = ["tar", "czf", "-", "-C", str(stage), "postgres.dump", "manifest.json", "compose.yml"]
                if full:
                    tar += ["-C", str(source_directory.parent), "source", "-C", str(ROOT), "data/qdrant"]
                producer = subprocess.Popen(tar, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    with pending.open("xb") as output:
                        os.chmod(pending, 0o600)
                        run(
                            [
                                "docker",
                                "run",
                                "--rm",
                                "-i",
                                "--network",
                                "none",
                                "--read-only",
                                "--user",
                                "0",
                                "--memory",
                                "256m",
                                "--cpus",
                                "0.5",
                                "--pids-limit",
                                "50",
                                "-v",
                                str(ROOT / "private/backup-public.json") + ":/key.json:ro",
                                "knowledgecenter/service:0.1.0",
                                "python",
                                "-m",
                                "knowledgecenter.backup_crypto",
                                "encrypt",
                                "--public-key",
                                "/key.json",
                            ],
                            stdin=producer.stdout,
                            stdout=output,
                        )
                        producer.stdout.close()
                        if producer.wait() != 0:
                            raise RuntimeError("archive_failed")
                        output.flush()
                        os.fsync(output.fileno())
                finally:
                    if producer.poll() is None:
                        producer.terminate()
                        producer.wait()
                pending.rename(target)
            if stopped:
                # A valid backup is not a successful maintenance operation until writers recover.
                resume_services()
                stopped = False
            status = {
                **base_status,
                "status": "success",
                "local_checkpoint_saved": True,
                "checkpoint_id": checkpoint,
                "kind": kind,
                "bytes": target.stat().st_size,
            }
            status["copy"] = publish(destination, storage, job["id"], target.name)
            if nas:
                status["nas_copy"] = status["copy"]
            plan = None
            if destination["mode"] == "object":
                try:
                    plan = runner("prune-plan", "--job-id", job["id"])
                    status["retained_unverified"] = plan["retained_unverified"]
                except RunnerFailure:
                    # The new upload was verified. A failed old-object GET only blocks rotation.
                    pass
            status["completed_at"] = dt.datetime.now(dt.UTC).isoformat()
            record_status(status)
            print(json.dumps(status))
            completed = True
        except Exception as error:
            pending.unlink(missing_ok=True)
            record_status(
                {
                    **base_status,
                    "status": "failed",
                    "checkpoint_id": checkpoint,
                    "kind": kind,
                    "error_code": getattr(error, "code", "backup_failed"),
                    "failed_at": dt.datetime.now(dt.UTC).isoformat(),
                    "error_type": type(error).__name__,
                    "local_checkpoint_saved": target.is_file(),
                    "nas_copy_required": nas,
                }
            )
            print(json.dumps({"status": "failed", "error_type": type(error).__name__}), file=sys.stderr)
            raise SystemExit(1) from None
        finally:
            try:
                if stopped:
                    try:
                        resume_services()
                    except Exception as error:
                        record_status(
                            {
                                **base_status,
                                "status": "failed",
                                "kind": kind,
                                "checkpoint_id": checkpoint,
                                "error_code": "resume_services_failed",
                                "failed_at": dt.datetime.now(dt.UTC).isoformat(),
                                "error_type": type(error).__name__,
                                "step": "resume_services",
                            }
                        )
                        print("Backup maintenance failed to resume project services.", file=sys.stderr)
                        raise SystemExit(1) from None
            finally:
                try:
                    # Fence destination changes before finish releases the active job.
                    if completed:
                        backup_retention.report(ROOT, "running")
                finally:
                    try:
                        runner("finish", "--job-id", job["id"])
                    except Exception:
                        if completed:
                            backup_retention.report(ROOT, "failed")
                        raise
        # Reached only after a committed success. Sync returns inside the try.
        retain(target, destination["mode"], storage, plan["removable"] if plan else None)
        if "--scheduled" in arguments:
            heartbeat()


if __name__ == "__main__":
    main()
