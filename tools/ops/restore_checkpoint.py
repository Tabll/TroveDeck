"""Authenticate and rehearse a full checkpoint in temporary, unpublished local containers.

Only an internal Docker network is created; no host port, live database, production
machine key, login or MCP token is used. Input files and failed stages remain private.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4

from knowledgecenter.backup_crypto import decrypt
from knowledgecenter.checkpoint_images import QDRANT_IMAGE, source_qdrant_image
from knowledgecenter import restore_receipt

ROOT = Path(__file__).resolve().parents[2]
LABEL = "knowledgecenter.restore-drill"


def run(args, *, input=None, timeout=180, check=True):
    result = subprocess.run(args, input=input, capture_output=True, timeout=timeout)
    if check and result.returncode:
        # Database diagnostics can include data; never print captured output here.
        raise RuntimeError("restore_command_failed")
    return result


def protected_json(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 65536:
            raise ValueError("restricted_input_required")
        return json.load(source)


def extract_checkpoint(archive_path, destination):
    """Validate the entire member list before extracting any checkpoint content."""
    with tarfile.open(archive_path) as archive:
        members = archive.getmembers()
        seen, total = set(), 0
        if len(members) > 100000:
            raise ValueError("too_many_checkpoint_files")
        for member in members:
            path = PurePosixPath(member.name)
            allowed = (
                path.as_posix() in {"postgres.dump", "manifest.json", "compose.yml", "source", "data/qdrant"}
                or path.parts[:1] == ("source",)
                or path.parts[:2] == ("data", "qdrant")
            )
            if (
                not allowed
                or path.is_absolute()
                or ".." in path.parts
                or path.as_posix() in seen
                or not (member.isfile() or member.isdir())
                or member.size < 0
            ):
                raise ValueError("invalid_checkpoint_member")
            seen.add(path.as_posix())
            total += member.size
        if not {"postgres.dump", "manifest.json", "compose.yml", "source", "data/qdrant"} <= seen:
            raise ValueError("full_checkpoint_required")
        if total + 1024**3 > shutil.disk_usage(destination).free:
            raise ValueError("insufficient_restore_space")
        for member in members:
            target = destination / member.name
            if member.isdir():
                target.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(descriptor, "wb") as output, archive.extractfile(member) as source:
                    shutil.copyfileobj(source, output)
    manifest = json.loads((destination / "manifest.json").read_text())
    if (
        manifest.get("format") != 1
        or manifest.get("kind") != "full"
        or manifest.get("machine_key_included") is not False
        or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", manifest.get("collection", ""))
        or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", manifest.get("model_revision", ""))
    ):
        raise ValueError("invalid_checkpoint_manifest")
    with (destination / "postgres.dump").open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != manifest.get("postgres_dump_sha256"):
            raise ValueError("database_checksum_mismatch")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--acceptance-state", type=Path)
    mode.add_argument("--current-data", action="store_true", help="Verify current data without synthetic IDs")
    parser.add_argument("--receipt-out", type=Path, help="Write a minimal current-data acceptance to a new private file")
    parser.add_argument("--backup-key", type=Path, default=ROOT / ".local/recovery/backup-recovery.json")
    parser.add_argument("--vault-recovery", type=Path, default=ROOT / ".local/recovery/vault-recovery.json")
    parser.add_argument("--postgres-major", type=int, choices=(17, 18), help="Rehearse an upward database upgrade")
    parser.add_argument("--service-image", default="knowledgecenter/service:0.1.0", help="Locally verified application image")
    args = parser.parse_args()
    os.umask(0o077)
    if args.receipt_out and (not args.current_data or not __debug__ or os.path.lexists(args.receipt_out)):
        raise ValueError("current_drill_and_new_receipt_required")
    expected_hash = restore_receipt.checkpoint_hash(args.checkpoint) if args.receipt_out else None
    endpoint = run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if os.environ.get("DOCKER_HOST") or not endpoint.stdout.decode().strip().startswith("unix://"):
        raise ValueError("local_docker_context_required")
    protected_json(args.vault_recovery)
    key = protected_json(args.backup_key)
    state = protected_json(args.acceptance_state) if args.acceptance_state else None
    if state is not None and (not state.get("label", "").startswith("验收·合成数据 ") or not state.get("run")):
        raise ValueError("completed_acceptance_state_required")
    prefix = "kc-restore-" + uuid4().hex[:12]
    stage = ROOT / ".local/recovery" / prefix
    stage.mkdir(mode=0o700, parents=True)
    archive_path = stage / "checkpoint.tar.gz"
    tick = time.monotonic()
    partial = stage / "checkpoint.partial"
    try:
        with args.checkpoint.open("rb") as source, partial.open("xb") as output:
            decrypt(source, output, base64.b64decode(key["private_key"], validate=True))
        partial.rename(archive_path)
    finally:
        partial.unlink(missing_ok=True)
    manifest = extract_checkpoint(archive_path, stage)
    archive_path.unlink()
    # Never launch an image selected by a checkpoint. Only rehearse tested
    # source versions against the locally pinned target, on the extracted copy.
    qdrant_source = source_qdrant_image(manifest)
    source_major = manifest.get("postgres_major", 17)
    postgres_major = args.postgres_major or source_major
    if source_major not in (17, 18) or postgres_major < source_major:
        raise ValueError("unsupported_database_version_or_downgrade")
    postgres_image = {17: "postgres:17.11-alpine", 18: "postgres:18.6-alpine"}[postgres_major]
    postgres_mount = "/var/lib/postgresql" if postgres_major >= 18 else "/var/lib/postgresql/data"
    if state is not None:
        (stage / "acceptance-state.json").write_text(json.dumps(state))
    verifier_script = "verify_restored_current.py" if args.current_data else "verify_restored.py"
    network, volume = prefix + "-net", prefix + "-pg"
    containers, network_created, volume_created = [], False, False
    report = {
        "status": "failed",
        "checkpoint_id": manifest["checkpoint_id"],
        "environment": "isolated-local",
        "phase": "temporary_network",
        "source_postgres_major": source_major,
        "restored_postgres_major": postgres_major,
        "source_qdrant_image": qdrant_source,
        "restored_qdrant_image": QDRANT_IMAGE,
    }
    try:
        run(["docker", "network", "create", "--internal", "--label", LABEL, network])
        network_created = True
        run(["docker", "volume", "create", "--label", LABEL, volume])
        volume_created = True
        report["phase"] = "temporary_services"
        pg, qdrant = prefix + "-postgres", prefix + "-qdrant"
        common = [
            "docker",
            "run",
            "-d",
            "--pull",
            "never",
            "--network",
            network,
            "--label",
            LABEL,
            "--memory",
            "1g",
            "--cpus",
            "1",
            "--pids-limit",
            "100",
        ]
        for name, alias, arguments in [
            (
                pg,
                "postgres",
                [
                    "-v",
                    volume + ":" + postgres_mount,
                    "-e",
                    "POSTGRES_USER=kc_restore",
                    "-e",
                    "POSTGRES_DB=kc_restore_drill",
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    postgres_image,
                    "postgres",
                    "-c",
                    "log_min_error_statement=panic",
                ],
            ),
            (
                qdrant,
                "qdrant",
                [
                    "-v",
                    str(stage / "data/qdrant") + ":/qdrant/storage",
                    "-e",
                    "QDRANT__TELEMETRY_DISABLED=true",
                    QDRANT_IMAGE,
                ],
            ),
        ]:
            # Include the exact owned name even if Docker creates but fails to start the container.
            containers.append(name)
            run(common + ["--name", name, "--network-alias", alias] + arguments)
        for _ in range(60):
            if (
                run(
                    [
                        "docker",
                        "exec",
                        pg,
                        "psql",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "kc_restore",
                        "-d",
                        "kc_restore_drill",
                        "-Atc",
                        "SELECT 1",
                    ],
                    check=False,
                ).returncode
                == 0
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("restore_database_not_ready")
        report["phase"] = "database_restore"
        with (stage / "postgres.dump").open("rb") as dump:
            result = subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    pg,
                    "pg_restore",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "kc_restore",
                    "-d",
                    "kc_restore_drill",
                    "--no-owner",
                    "--no-acl",
                    "--exit-on-error",
                ],
                stdin=dump,
                capture_output=True,
                timeout=600,
            )
            if result.returncode:
                raise RuntimeError("database_restore_failed")
        verifier = prefix + "-verify"
        report["phase"] = "business_verification"
        containers.append(verifier)
        run(
            [
                "docker",
                "run",
                "--name",
                verifier,
                "--pull",
                "never",
                "--network",
                network,
                "--label",
                LABEL,
                "--read-only",
                "--user",
                "0",
                "--memory",
                "512m",
                "--cpus",
                "1",
                "--pids-limit",
                "80",
                "--tmpfs",
                "/tmp:size=64m,noexec,nosuid",
                "-v",
                str(stage) + ":/restore",
                "-v",
                str(args.vault_recovery.resolve()) + ":/recovery.json:ro",
                "-v",
                str(ROOT / "tools/ops" / verifier_script) + ":/verify.py:ro",
                "-e",
                "KB_ENVIRONMENT=restore",
                "-e",
                "KB_DATABASE_URL=postgresql+psycopg://kc_restore@postgres/kc_restore_drill",
                "-e",
                "KB_SOURCE_ROOT=/restore/source",
                "-e",
                "KB_VAULT_MACHINE_KEY_FILE=/restore/new-machine.json",
                "-e",
                "KB_QDRANT_URL=http://qdrant:6333",
                "-e",
                "KB_COLLECTION=" + manifest["collection"],
                "-e",
                "KB_EMBEDDING_REVISION=" + manifest.get("local_model_revision", manifest["model_revision"]),
                args.service_image,
                "python",
                "/verify.py",
            ],
            timeout=600,
        )
        report.update(json.loads((stage / "verification.json").read_text()))
        report["status"] = "success"
        report["phase"] = "complete"
    finally:
        cleanup_ok = True
        cleanup_commands = [["docker", "rm", "-f", name] for name in reversed(containers)]
        if volume_created:
            cleanup_commands.append(["docker", "volume", "rm", volume])
        if network_created:
            cleanup_commands.append(["docker", "network", "rm", network])
        for command in cleanup_commands:
            try:
                cleanup_ok = run(command, check=False).returncode == 0 and cleanup_ok
            except Exception:
                cleanup_ok = False
        if not cleanup_ok:
            report.update(status="failed", phase="temporary_resource_cleanup")
        report.update(
            elapsed_seconds=round(time.monotonic() - tick, 3),
            temporary_resources_removed=cleanup_ok,
            temporary_names={"containers": containers, "network": network, "volume": volume},
        )
        (stage / "report.json").write_text(json.dumps(report, indent=2))
        print("Protected restore report:", (stage / "report.json").relative_to(ROOT))
    if not cleanup_ok:
        raise RuntimeError("restore_resource_cleanup_incomplete")
    if args.receipt_out:
        restore_receipt.issue(args.receipt_out, args.checkpoint, expected_hash, manifest, report)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(
            "Restore rehearsal failed: " + type(error).__name__ + ". Inspect the protected stage."
        ) from None
