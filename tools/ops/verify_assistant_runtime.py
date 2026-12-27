"""Verify the assistant in a disposable database with the production role split."""

import argparse
import datetime as dt
import json
import os
import pwd
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4


def stage_dir() -> Path:
    if custom := os.environ.get("KC_STAGE_DIR"):
        return Path(custom)
    user = os.environ.get("SUDO_USER")
    return Path(pwd.getpwnam(user).pw_dir) if user else Path.home()


STAGING = stage_dir()

ROOT = Path("/srv/knowledgecenter")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--image", default="knowledgecenter/service:0.1.0")
parser.add_argument("--component", choices=["assistant", "storage", "embedding", "workspace", "membership", "vault", "memory", "foundation", "documents", "results", "web", "speech", "billing", "blocks"], default="assistant")
args = parser.parse_args()
if not args.image.startswith("knowledgecenter/service:"):
    raise SystemExit("Only a TroveDeck service image is allowed")
# Supplied explicitly by the caller; only the repository synthetic probe is run.
PROBE = (STAGING / f"{args.component}_probe.py").read_text()


def checked(args, **kwargs):
    return subprocess.run(args, capture_output=True, check=True, timeout=120, **kwargs)


def main():
    os.umask(0o077)
    prefix = f"kc-{args.component}-probe-" + uuid4().hex[:12]
    containers, network_created = [], False
    report = {"status": "started", "isolated_database": True, "live_database_modified": False}
    try:
        for image in ("postgres:18.6-alpine", args.image):
            architecture = checked(["docker", "image", "inspect", "--format", "{{.Architecture}}", image])
            if architecture.stdout.strip() != b"amd64":
                raise RuntimeError("The server probe requires verified linux/amd64 images")
        with tempfile.TemporaryDirectory(prefix=prefix, dir=ROOT / "private") as directory:
            script = Path(directory) / "probe.py"
            script.write_text(PROBE)
            script.chmod(0o644)
            extra_mounts = []
            if args.component == "storage":
                fixture = Path(directory) / "object_fixture.py"
                fixture.write_text((STAGING / "storage_object_fixture.py").read_text())
                fixture.chmod(0o644)
                extra_mounts = ["-v", str(fixture) + ":/object_fixture.py:ro"]
            checked(
                [
                    "docker",
                    "network",
                    "create",
                    "--internal",
                    "--label",
                    "knowledgecenter.assistant-probe",
                    prefix,
                ]
            )
            network_created = True
            pg = prefix + "-pg"
            containers.append(pg)
            checked(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    pg,
                    "--pull",
                    "never",
                    "--network",
                    prefix,
                    "--network-alias",
                    "postgres",
                    "--memory",
                    "512m",
                    "--cpus",
                    "0.5",
                    "--tmpfs",
                    "/var/lib/postgresql",
                    "-e",
                    "POSTGRES_USER=kc_assistant_probe",
                    "-e",
                    "POSTGRES_DB=kc_assistant_probe",
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    "postgres:18.6-alpine",
                ]
            )
            for _ in range(60):
                result = subprocess.run(
                    ["docker", "exec", pg, "pg_isready", "-h", "127.0.0.1", "-U", "kc_assistant_probe"],
                    capture_output=True,
                )
                if not result.returncode:
                    break
                state = checked(["docker", "inspect", "--format", "{{.State.Running}}", pg])
                if state.stdout.strip() != b"true":
                    diagnostics = subprocess.run(["docker", "logs", pg], capture_output=True)
                    (ROOT / "private/assistant-probe-database.log").write_bytes(
                        diagnostics.stdout + diagnostics.stderr
                    )
                    raise RuntimeError("Isolated database exited during startup")
                time.sleep(1)
            else:
                diagnostics = subprocess.run(["docker", "logs", pg], capture_output=True)
                (ROOT / "private/assistant-probe-database.log").write_bytes(
                    diagnostics.stdout + diagnostics.stderr
                )
                report.update(status="failed", phase="isolated_database_startup")
                raise RuntimeError("Isolated database was not ready")
            app = prefix + "-app"
            containers.append(app)
            result = checked(
                [
                    "docker",
                    "run",
                    "--name",
                    app,
                    "--pull",
                    "never",
                    "--network",
                    prefix,
                    "--read-only",
                    "--memory",
                    "768m",
                    "--cpus",
                    "0.75",
                    "--pids-limit",
                    "100",
                    "--tmpfs",
                    "/tmp:size=1536m" if args.component == "storage" else "/tmp:size=64m",
                    "-v",
                    str(script) + ":/probe.py:ro",
                    "-e",
                    "KB_ENVIRONMENT=development",
                    "-e",
                    "KB_PUBLIC_BASE_URL=http://testserver",
                    "-e",
                    "KB_DATABASE_URL=postgresql+psycopg://kc_assistant_probe@postgres/kc_assistant_probe",
                    "-e",
                    "KB_DATA_ROOT=/tmp/data",
                    "-e",
                    "KB_VAULT_MACHINE_KEY_FILE=/tmp/machine.json",
                    "-e",
                    "KB_SOURCE_ROOT=/tmp/source",
                    *extra_mounts,
                    args.image,
                    "python",
                    "/probe.py",
                ],
                text=True,
            )
            report.update(json.loads(result.stdout.strip().splitlines()[-1]), status="success")
    except subprocess.CalledProcessError as error:
        report.update(status="failed", error_type=type(error).__name__)
        (ROOT / f"private/{args.component}-probe-error.log").write_bytes(
            error.stderr.encode() if isinstance(error.stderr, str) else error.stderr or b""
        )
        raise RuntimeError("Runtime probe failed; inspect restricted synthetic probe log") from None
    except Exception as error:
        report.update(status="failed", error_type=type(error).__name__)
        raise
    finally:
        cleanup = True
        for name in reversed(containers):
            cleanup = (
                subprocess.run(["docker", "rm", "-f", name], capture_output=True).returncode == 0 and cleanup
            )
        if network_created:
            cleanup = (
                subprocess.run(["docker", "network", "rm", prefix], capture_output=True).returncode == 0
                and cleanup
            )
        report.update(temporary_resources_removed=cleanup, completed_at=dt.datetime.now(dt.UTC).isoformat())
        if not cleanup:
            report["status"] = "failed"
        (ROOT / f"reports/{args.component}-runtime-verification.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    if report["status"] != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
