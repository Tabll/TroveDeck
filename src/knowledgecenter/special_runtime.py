"""Host-only runtime and model checks. No Docker access is exposed through the API."""

import datetime as dt
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import backup_retention as backups
from . import rollback_images as images
from . import special_files as files
from .storage_guard import require_nas_mount

MODEL = "knowledgecenter/models:0.1.0"
STAMP = r"([0-9]{8}T[0-9]{6}Z)"
MODEL_TAG = re.compile(r"knowledgecenter/models:rollback-(?:[a-z0-9]+-)*" + STAMP)
SPECIAL_TAG = re.compile(r"knowledgecenter/(service|worker|models):(?:nas-rollback-|before-)" + STAMP)
INFERENCE = """import math,server
server.load()
result=server.encode(['TroveDeck 模型回滚验证'])
v=result['items'][0]
if (result['revision']!=server.REVISION or len(v['dense'])!=1024 or not v['sparse']
    or not all(math.isfinite(x) for x in v['dense']+list(v['sparse'].values()))
    or sum(x*x for x in v['dense'])<0.9):
    raise RuntimeError('invalid_embedding')
print('verified')
"""


@dataclass
class Runtime:
    images: images.Images
    mounts: set
    services: dict
    model_root: Path
    revision: str
    manifest_hash: str = ""

    def weights(self):
        return backups._hash([str(self.model_root), self.revision, self.manifest_hash])

    def identity(self):
        return backups._hash([self.images.tags, self.services, self.weights()])


def observe(compose):
    inventory = images.Images.read(include_models=True)
    roles = ("kb-models", "postgres", "kb-service", "kb-worker", "qdrant")
    selected = {}
    for role in roles:
        ids = images.docker(*compose[1:], "ps", "--quiet", role)
        if len(ids) != 1 or not re.fullmatch("[a-f0-9]{64}", ids[0]):
            raise ValueError("missing_migration_service")
        selected[ids[0]] = role
    containers = images.docker("ps", "--all", "--no-trunc", "--quiet")
    if not all(re.fullmatch("[a-f0-9]{64}", i) for i in containers):
        raise ValueError("invalid_container")
    volumes = set()
    services = {}
    model_root = None
    for offset in range(0, len(containers), 100):
        batch = containers[offset : offset + 100]
        fmt = '{{.Id}} {{.Image}} {{.State.Running}} {{if index .State "Health"}}{{.State.Health.Status}}{{else}}none{{end}} {{json .Mounts}}'
        rows = images.docker("container", "inspect", "--format", fmt, *batch)
        if len(rows) != len(batch):
            raise ValueError("container_inventory_changed")
        for row in rows:
            cid, image, running, health, raw = row.split(" ", 4)
            mounts = json.loads(raw) or []
            volumes.update(Path(m["Source"]).resolve() for m in mounts if m.get("Source"))
            if cid not in selected:
                continue
            role = selected[cid]
            if running != "true" or (
                health != "healthy" and (role not in ("kb-worker", "qdrant") or health != "none")
            ):
                raise ValueError("unhealthy_service")
            bindings = {m["Destination"]: m["Source"] for m in mounts if m.get("Source")}
            if role == "kb-models":
                if not any(
                    m["Destination"] == "/model" and not m["RW"] and m["Type"] == "bind" for m in mounts
                ):
                    raise ValueError("unsafe_model_binding")
                model_root = Path(bindings["/model"])
            services[role] = dict(image=image, bindings=bindings)
    if set(services) != set(roles) or services["kb-models"]["image"] != inventory.tags[MODEL]:
        raise ValueError("runtime_image_mismatch")
    for role, repo in images.REPOSITORIES.items():
        if services["kb-" + role]["image"] != inventory.tags[repo + ":0.1.0"]:
            raise ValueError("application_runtime_mismatch")
    if model_root.resolve() != model_root or not model_root.is_absolute() or "," in str(model_root):
        raise ValueError("invalid_model_directory")
    manifest = model_root / "manifest.json"
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 1024**2:
        raise ValueError("invalid_model_manifest")
    metadata = json.loads(manifest.read_bytes())
    revision = metadata["revision"]
    if not re.fullmatch("(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
        raise ValueError("invalid_model_revision")
    return Runtime(inventory, volumes, services, model_root, revision, backups._hash(metadata))


def probe(runtime, model):
    """Only on enrollment or a real transition, by exact image ID and without network access."""
    if not MODEL_TAG.fullmatch(model["tag"]) or runtime.images.tags[model["tag"]] != model["previous"]:
        raise ValueError("unbound_model")
    label = "io.knowledgecenter.model-probe=" + uuid4().hex
    command = [
        "docker",
        "run",
        "--rm",
        "--label",
        label,
        "--pull",
        "never",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "10001:10001",
        "--memory",
        "6g",
        "--cpus",
        "2",
        "--pids-limit",
        "128",
        "--tmpfs",
        "/tmp:size=256m,noexec,nosuid",
        "--mount",
        f"type=bind,src={runtime.model_root},dst=/model,readonly",
        "-e",
        "KB_EMBEDDING_REVISION=" + runtime.revision,
        "--entrypoint",
        "python",
        model["previous"],
        "-c",
        INFERENCE,
    ]
    try:
        result = subprocess.run(command, capture_output=True, check=True, timeout=480)
    except subprocess.TimeoutExpired:
        # Killing the CLI does not stop the probe. Stop only the uniquely labelled helper.
        running = images.docker("ps", "--no-trunc", "-q", "--filter", "label=" + label)
        if len(running) == 1 and re.fullmatch("[0-9a-f]{64}", running[0]):
            images.docker("container", "stop", "--time", "5", running[0])
        raise
    if result.stdout.splitlines()[-1:] != [b"verified"]:
        raise ValueError("model_probe_failed")


def model_plan(root, runtime, prior, now, *, enrolling=False, candidate=None):
    """Follow the successful update chain, never the image build timestamp or tag ordering."""
    inventory = runtime.images
    tags = {tag: v for tag, v in inventory.tags.items() if tag.startswith("knowledgecenter/models:rollback-")}
    history = {}
    records = [files.record(p) for p in (root / "reports").glob("*model*update*.json")]
    if candidate is not None:
        records.append(candidate)
    for r in records:
        tag = r["rollback_tag"]
        match = MODEL_TAG.fullmatch(tag)
        at = dt.datetime.fromisoformat(r["updated_at"])
        if (
            not match
            or not dt.timedelta(0) <= at - backups._upgrade_time(match[1]) <= dt.timedelta(hours=1)
            or at > now
        ):
            raise ValueError("invalid_model_receipt_time")
        before, after = r["previous_image"], r["current_image"]
        if (
            not images.DIGEST.fullmatch(before)
            or not images.DIGEST.fullmatch(after)
            or before == after
            or tag in history
            or r.get("status", "success") != "success"
        ):
            raise ValueError("invalid_model_receipt")
        history[tag] = dict(
            tag=tag,
            previous=before,
            current=after,
            at=at.isoformat(),
            record=backups._hash(r),
            legacy="status" not in r,
        )
    if not history and not tags and prior is None:
        return None, {}
    if (
        not history
        or tags.keys() - history.keys()
        or any(history[tag]["previous"] != ident for tag, ident in tags.items())
    ):
        raise ValueError("unknown_or_replaced_model")
    entries = sorted(history.values(), key=lambda v: dt.datetime.fromisoformat(v["at"]))
    newest = entries[-1]
    if prior is None and newest["legacy"] and not enrolling:
        raise ValueError("unverified_first_model_transition")
    if (
        newest["current"] != inventory.tags[MODEL]
        or tags.get(newest["tag"]) != newest["previous"]
        or newest["previous"] == inventory.tags[MODEL]
    ):
        raise ValueError("missing_verified_previous_model")
    if prior:
        entry = {k: v for k, v in prior.items() if k != "weights"}
        if history.get(prior["tag"]) != entry or prior["tag"] not in tags:
            raise ValueError("previous_model_lost")
        start = entries.index(entry)
    else:
        start = min(entries.index(history[tag]) for tag in tags)
    for before, after in zip(entries[start:], entries[start + 1 :]):
        if (
            before["current"] != after["previous"]
            or dt.datetime.fromisoformat(before["at"]) >= dt.datetime.fromisoformat(after["at"])
            or (after["legacy"] and not enrolling)
        ):
            raise ValueError("discontinuous_model_history")
    obsolete = {v["tag"]: v["previous"] for v in entries[start:-1]}
    if set(tags) != {newest["tag"], *obsolete}:
        raise ValueError("unexpected_model_tags")
    return dict(newest, weights=runtime.weights()), obsolete


def validate_tags(runtime, drop):
    for tag, ident in drop.items():
        if (
            not (MODEL_TAG.fullmatch(tag) or SPECIAL_TAG.fullmatch(tag))
            or runtime.images.tags.get(tag) != ident
            or tag in runtime.images.references
            or ident in runtime.images.used
            or ident == runtime.images.tags[MODEL]
        ):
            raise ValueError("special_tag_unsafe")


def remove_tags(runtime, drop):
    pending = dict(drop)
    for tag, expected in sorted(drop.items()):
        current = images.Images.read(include_models=True)
        if current.tags != runtime.images.tags:
            raise ValueError("special_images_changed")
        runtime.images = current
        validate_tags(runtime, pending)
        if images.docker("image", "inspect", "--format", "{{.Id}}", tag) != [expected]:
            raise ValueError("special_image_changed")
        images.docker("image", "rm", "--no-prune", tag)
        del runtime.images.tags[tag], pending[tag]
    if drop and images.Images.read(include_models=True).tags != runtime.images.tags:
        raise ValueError("special_image_retirement_incomplete")


def verify_storage(root, config, runtime, kinds, facts):
    if "database" in kinds or "permissions" in kinds:
        active = root / "data/postgres18"
        version = active / "18/docker/PG_VERSION"
        if (
            facts["major"] != 18
            or active.resolve() != active
            or version.resolve() != version
            or version.read_text().strip() != "18"
            or runtime.services["postgres"]["bindings"].get("/var/lib/postgresql") != str(active)
        ):
            raise ValueError("wrong_active_database")
    if "nas" in kinds:
        target = Path(config["KB_SOURCE_DIRECTORY"])
        if config["KB_STORAGE_MODE"] != "nas" or not facts["original_root"] or target == root / "source":
            raise ValueError("source_not_migrated")
        require_nas_mount(target, config["KB_SOURCE_STORAGE_ID"])
        if any(
            runtime.services[role]["bindings"].get("/data/source") != str(target)
            for role in ("kb-service", "kb-worker")
        ):
            raise ValueError("wrong_active_source")
