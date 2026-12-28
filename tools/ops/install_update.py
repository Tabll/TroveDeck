"""Update only TroveDeck application images/source; no first-run key operations."""

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import pwd
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path


def stage_dir() -> Path:
    if custom := os.environ.get("KC_STAGE_DIR"):
        return Path(custom)
    user = os.environ.get("SUDO_USER")
    return Path(pwd.getpwnam(user).pw_dir) if user else Path.home()


STAGING = stage_dir()

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--migrate-from", choices=["0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", "0026", "0027", "0028"])
parser.add_argument("--migrate-to", choices=["0009", "0010", "0011", "0012", "0013", "0014", "0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", "0026", "0027", "0028", "0029"])
parser.add_argument("--protect-checkpoint", action="store_true", help="Require and pin a verified pre-update full backup even without a schema change")
args = parser.parse_args()
if not (args.protect_checkpoint or args.migrate_to):
    raise SystemExit("Application updates require --protect-checkpoint and a verified full backup")
if bool(args.migrate_from) != bool(args.migrate_to):
    raise SystemExit("Both explicit migration revisions are required")
if args.migrate_to and (args.migrate_from, args.migrate_to) not in {
    ("0008", "0009"),
    ("0009", "0010"),
    ("0010", "0011"),
    ("0011", "0012"),
    ("0012", "0013"),
    ("0013", "0014"),
    ("0014", "0015"),
    ("0015", "0016"),
    ("0016", "0017"),
    ("0017", "0018"),
    ("0018", "0019"),
    ("0019", "0020"),
    ("0020", "0021"),
    ("0021", "0022"),
    ("0022", "0023"),
    ("0023", "0024"),
    ("0024", "0025"),
    ("0025", "0026"),
    ("0026", "0027"),
    ("0027", "0028"),
    ("0028", "0029"),
}:
    raise SystemExit("Only one reviewed adjacent migration is permitted")

root = Path(os.environ.get("KC_ROOT", "/srv/knowledgecenter"))
maintenance_lock = (root / "private/backup.lock").open("a")
try:
    fcntl.flock(maintenance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit("Another backup or index/deployment operation is in progress") from None

material_catalog = root / "private/rollback-retention.json"
if os.path.lexists(material_catalog):
    if material_catalog.is_symlink() or not material_catalog.is_file():
        raise RuntimeError("Unsafe rollback catalog")
    if json.loads(material_catalog.read_bytes())["retiring"] is not None:
        raise RuntimeError("Reconcile interrupted rollback cleanup before installing another update")


special_catalog = root / "private/special-retention.json"
if os.path.lexists(special_catalog) or os.path.lexists(root / "private/special-retention.enabled"):
    if special_catalog.is_symlink() or not special_catalog.is_file() or special_catalog.stat().st_mode & 0o077:
        raise RuntimeError("Missing or unsafe special catalog")
    special_state = json.loads(special_catalog.read_bytes())
    checksum = special_state.pop("checksum", None)
    canonical = json.dumps(special_state, sort_keys=True, separators=(",", ":")).encode()
    if special_state["retiring"] is not None or hashlib.sha256(canonical).hexdigest() != checksum:
        raise RuntimeError("Reconcile interrupted special cleanup before installing another update")
if any((root / "private").glob(".retiring-*")):
    raise RuntimeError("Review incomplete migration cleanup before installing another update")


def schema_revision():
    result = subprocess.run(
        [
            "docker",
            "exec",
            "knowledgecenter-postgres-1",
            "psql",
            "-U",
            "kc_owner",
            "-d",
            "knowledgecenter",
            "-At",
            "-c",
            "SELECT version_num FROM alembic_version",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


before_schema = schema_revision()
checkpoint = None
if args.migrate_to or args.protect_checkpoint:
    if args.migrate_from and before_schema != args.migrate_from:
        raise RuntimeError("Unexpected schema; inspect state instead of replaying an unknown update")
    current_report = root / "reports/backup-verification.json"
    checkpoint = json.loads((current_report if before_schema >= "0015" else root / "reports/nas-backup-verification.json").read_text())
    age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(checkpoint["completed_at"])
    if checkpoint.get("status") != "success" or not dt.timedelta(0) <= age <= dt.timedelta(hours=1):
        raise RuntimeError("A verified complete checkpoint from the last hour is required")
    if not re.fullmatch(r"full-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.kcb", checkpoint["filename"]):
        raise RuntimeError("A full checkpoint is required")
    if before_schema >= "0015":
        # Re-read the configured destination using the installed runtime. No secrets
        # are read by this host script; the service CLI checks cloud SHA-256.
        import importlib.util
        spec = importlib.util.spec_from_file_location("host_backup", root / "app/deploy/backup.py")
        host_backup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(host_backup)
        proof = host_backup.runner("verify", "--job-id", checkpoint["job_id"])
        if (
            proof["sha256"] != checkpoint["sha256"]
            or proof["filename"] != checkpoint["filename"]
            or proof["destination"] != checkpoint["destination"]
        ):
            raise RuntimeError("Checkpoint readback mismatch")
        directories = ["backups"]
        if proof["destination"]["mode"] == "nas":
            config = host_backup.storage_configuration()
            from knowledgecenter.storage_guard import require_nas_mount
            remote = Path(config["KB_NAS_BACKUP_DIRECTORY"])
            require_nas_mount(remote, config["KB_NAS_BACKUP_STORAGE_ID"])
            directories.append(str(remote))
    else:
        directories = ["backups", "nas/backup"]
    for directory in directories:
        target = root / directory / checkpoint["filename"]
        if target.is_symlink() or not target.is_file() or target.stat().st_nlink != 1:
            raise RuntimeError("Unsafe checkpoint")
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checkpoint["sha256"]:
                raise RuntimeError("Checkpoint readback mismatch")
compose = [
    "docker",
    "compose",
    "--env-file",
    str(root / "private/compose.env"),
    "-f",
    str(root / "app/deploy/compose.yml"),
]
images = ["knowledgecenter/service:0.1.0", "knowledgecenter/worker:0.1.0"]
old = {}
for name, service in zip(images, ("kb-service", "kb-worker"), strict=True):
    old[name] = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", name], text=True
    ).strip()
    previous_container = subprocess.check_output(compose + ["ps", "--quiet", service], text=True).strip()
    previous_running = subprocess.check_output(
        ["docker", "container", "inspect", "--format", "{{.Image}}", previous_container], text=True
    ).strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", old[name]) or old[name] != previous_running:
        raise RuntimeError("Installed tag does not match the running application")
stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
rollback = root / "private" / ("application-before-" + stamp + ".tar.gz")
rollback_tags = {name: name.split(":", 1)[0] + ":rollback-" + stamp for name in images}
existing = subprocess.check_output(
    ["docker", "image", "ls", "--all", "--format", "{{.Repository}}:{{.Tag}}"], text=True
).splitlines()
if set(rollback_tags.values()).intersection(existing):
    raise RuntimeError("Rollback tag already exists")
if checkpoint:
    receipt = root / "private" / ("application-before-" + stamp + ".checkpoint")
    if any(p.name >= receipt.name for p in receipt.parent.glob("application-before-*.checkpoint")):
        raise RuntimeError("Non-monotonic installation time")
    record = {key: checkpoint[key] for key in ("filename", "sha256")}
    # An archive or a started installation alone must never evict a known rollback point.
    with receipt.open("x") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump({**record, "state": "pending"}, output)
        output.flush()
        os.fsync(output.fileno())
with rollback.open("xb") as stream:
    os.fchmod(stream.fileno(), 0o600)
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        archive.add(root / "app", arcname="app")
    stream.flush()
    os.fsync(stream.fileno())
with rollback.open("rb") as stream:
    source_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
for name, image_id in old.items():
    subprocess.run(["docker", "tag", image_id, rollback_tags[name]], check=True)
with tarfile.open(STAGING / "knowledgecenter-release.tar.gz") as archive:
    members = archive.getmembers()
    allowed = {
        "pyproject.toml",
        "LICENSE",
        "uv.lock",
        "src",
        "alembic.ini",
        "migrations",
        "deploy",
        "services",
        ".dockerignore",
        "web",
    }
    if any(Path(m.name).parts[0] not in allowed or ".local" in Path(m.name).parts for m in members):
        raise RuntimeError("Release package is outside the project whitelist")
    archive.extractall(root / "app", filter="data")
result = subprocess.run(["docker", "load", "-i", str(STAGING / "kc-application-amd64.tar")], capture_output=True)
if result.returncode:
    raise RuntimeError("Application image load failed")
# Migrations are explicitly opted into and use a short-lived owner container.
if args.migrate_to:
    subprocess.run(compose + ["stop", "kb-service", "kb-worker"], check=True)
    admin = str(root / "private/admin-database-url") + ":/run/secrets/database-url:ro"
    migration = subprocess.run(
        compose
        + ["run", "--rm", "--no-deps", "-v", admin, "kb-service", "alembic", "upgrade", args.migrate_to],
        capture_output=True,
    )
    if migration.returncode or schema_revision() != args.migrate_to:
        # The stopped original containers still refer to their original image IDs.
        subprocess.run(
            ["docker", "start", "knowledgecenter-kb-service-1", "knowledgecenter-kb-worker-1"], check=True
        )
        raise RuntimeError("Migration failed; original containers restarted. Inspect before retrying.")
subprocess.run(
    compose
    + [
        "up",
        "-d",
        "--no-deps",
        "--wait",
        "--wait-timeout",
        "180",
        "--no-build",
        "--pull",
        "never",
        "kb-service",
        "kb-worker",
    ],
    check=True,
)
report = {
    "previous_images": old,
    "current_images": {},
    "source_rollback": str(rollback),
    "schema_before": before_schema,
    "schema_after": schema_revision(),
    "checkpoint": checkpoint["filename"] if checkpoint else None,
}
if report["schema_after"] != (args.migrate_to or before_schema):
    raise RuntimeError("Unexpected schema after update")
for name, service in zip(images, ("kb-service", "kb-worker"), strict=True):
    report["current_images"][name] = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", name], text=True
    ).strip()
    container = subprocess.check_output(compose + ["ps", "--quiet", service], text=True).strip()
    status = subprocess.check_output(
        ["docker", "container", "inspect", "--format",
         "{{.Image}} {{.State.Running}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
         container], text=True,
    ).split()
    expected = "healthy" if service == "kb-service" else "none"
    if status != [report["current_images"][name], "true", expected]:
        raise RuntimeError("Application verification failed")
with open(STAGING / "kc-application-amd64.tar", "rb") as stream:
    report["archive_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
(root / "reports/application-update.json").write_text(json.dumps(report, indent=2))
if checkpoint:
    # Commit under backup.lock, only after Compose readiness, schema and image checks.
    material = {"source": source_sha256}
    with rollback.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != source_sha256:
            raise RuntimeError("Rollback source archive changed")
    for name, role in zip(images, ("service", "worker"), strict=True):
        observed = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", rollback_tags[name]], text=True
        ).strip()
        if observed != old[name]:
            raise RuntimeError("Rollback image verification failed")
        material[role] = old[name]
    record["rollback"] = material
    with tempfile.NamedTemporaryFile(mode="w", dir=receipt.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump({**record, "state": "success"}, output)
            output.flush()
            os.fsync(output.fileno())
            temporary.replace(receipt)
            directory_fd = os.open(receipt.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            temporary.unlink(missing_ok=True)
print(json.dumps(report))
