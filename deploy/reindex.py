#!/usr/bin/env python3
"""Rebuild/switch a collection in a short maintenance window; retain the old collection for rollback."""

import argparse
import fcntl
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

ROOT = Path("/srv/knowledgecenter")
ENV = ROOT / "private/compose.env"
COMPOSE = ["docker", "compose", "--env-file", str(ENV), "-f", str(ROOT / "app/deploy/compose.yml")]
DEFAULTS = {
    "KB_COLLECTION": "kb_chunks_bgem3_v1",
    "KB_EMBEDDING_REVISION": "5617a9f61b028005a4858fdac845db406aefb181",
    "KB_MODEL_DIRECTORY": str(ROOT / "model"),
}


def run(args):
    result = subprocess.run(args, capture_output=True)
    if result.returncode:
        raise RuntimeError("maintenance_command_failed")
    return result.stdout


def read_config():
    values = dict(DEFAULTS)
    for line in ENV.read_text().splitlines():
        key, _, value = line.partition("=")
        if key in values:
            values[key] = value
    return values


def write_config(values):
    lines = [line for line in ENV.read_text().splitlines() if line.partition("=")[0] not in DEFAULTS]
    text = "\n".join(lines + [key + "=" + value for key, value in values.items()]) + "\n"
    temp = ENV.with_suffix(".next")
    descriptor = os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w") as output:
        output.write(text)
        output.flush()
        os.fsync(output.fileno())
    temp.replace(ENV)


def model_ready():
    run(COMPOSE + ["up", "-d", "--no-build", "--pull", "never", "kb-models"])
    for _ in range(120):
        state = (
            run(["docker", "inspect", "--format", "{{.State.Health.Status}}", "knowledgecenter-kb-models-1"])
            .decode()
            .strip()
        )
        if state == "healthy":
            return
        time.sleep(2)
    raise RuntimeError("model_not_ready")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["rebuild", "rollback"])
    parser.add_argument("--collection", required=True)
    parser.add_argument("--model-directory", type=Path)
    args = parser.parse_args()
    schema = run(["docker", "exec", "knowledgecenter-postgres-1", "psql", "-U", "kc_owner", "-d", "knowledgecenter", "-Atc", "SELECT version_num FROM alembic_version"]).decode().strip()
    if schema >= "0016":
        raise SystemExit("Use Settings > 检索模型 for model/index migrations on schema 0016 and later.")
    if not re.fullmatch(r"kb_[a-z0-9_]{3,80}", args.collection):
        raise SystemExit("Invalid collection name")
    stage = ROOT / "private/index-transitions" / args.collection
    stage.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chown(stage, 10001, 10001)
    history = stage / "transition.json"
    plan = stage / "plan.json"
    current = read_config()
    if args.command == "rebuild":
        directory = (args.model_directory or Path(current["KB_MODEL_DIRECTORY"])).resolve()
        if not directory.is_relative_to(ROOT) or not (directory / "manifest.json").is_file():
            raise SystemExit("Place the verified new model under /srv/knowledgecenter first")
        revision = json.loads((directory / "manifest.json").read_text())["revision"]
        if not re.fullmatch("[a-f0-9]{40}", revision):
            raise SystemExit("Invalid fixed model revision")
        target = {
            "KB_COLLECTION": args.collection,
            "KB_EMBEDDING_REVISION": revision,
            "KB_MODEL_DIRECTORY": str(directory),
        }
        if history.exists():
            transition = json.loads(history.read_text())
            if transition["new"] != target:
                raise SystemExit("Existing transition configuration differs")
        else:
            if args.collection == current["KB_COLLECTION"]:
                raise SystemExit("Use a new collection name")
            transition = {"old": current, "new": target}
            history.write_text(json.dumps(transition, indent=2))
            history.chmod(0o600)
    else:
        transition = json.loads(history.read_text())
        if current != transition["new"]:
            raise SystemExit("The requested transition is not active")

    def interrupted(signum, frame):
        raise RuntimeError("maintenance_interrupted")

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    maintenance = COMPOSE + [
        "run",
        "--rm",
        "--no-deps",
        "-e",
        "KB_MAINTENANCE=offline",
        "-v",
        str(stage) + ":/maintenance",
        "kb-service",
        "python",
        "-m",
        "knowledgecenter.index_admin",
    ]
    with (ROOT / "private/backup.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stopped = False
        try:
            stopped = True
            run(COMPOSE + ["stop", "kb-worker", "kb-service"])
            if args.command == "rebuild":
                write_config(transition["new"])
                model_ready()
                run(
                    maintenance
                    + [
                        "prepare",
                        "--plan",
                        "/maintenance/plan.json",
                        "--source-collection",
                        transition["old"]["KB_COLLECTION"],
                    ]
                )
                run(maintenance + ["activate", "--plan", "/maintenance/plan.json"])
            else:
                run(maintenance + ["rollback", "--plan", "/maintenance/plan.json"])
                write_config(transition["old"])
                model_ready()
            run(COMPOSE + ["up", "-d", "--no-build", "--pull", "never", "kb-service", "kb-worker"])
            stopped = False
        except Exception:
            # Activation is a single SQL transaction. Reverse it before returning to the old model.
            if plan.exists() and json.loads(plan.read_text()).get("state") in {"prepared", "active"}:
                run(maintenance + ["rollback", "--plan", "/maintenance/plan.json"])
            write_config(transition["old"])
            model_ready()
            raise
        finally:
            if stopped:
                run(COMPOSE + ["up", "-d", "--no-build", "--pull", "never", "kb-service", "kb-worker"])
    print(
        json.dumps(
            {"status": "success", "operation": args.command, "collection": read_config()["KB_COLLECTION"]}
        )
    )


if __name__ == "__main__":
    main()
