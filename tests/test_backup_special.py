"""Synthetic old cluster, NAS marker and Docker metadata. No production paths or images."""

import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from knowledgecenter import backup_crypto
from knowledgecenter import backup_retention as bk
from knowledgecenter import restore_receipt as drill
from knowledgecenter import rollback_images as images
from knowledgecenter import special_files as files
from knowledgecenter import special_migrations as migrations
from knowledgecenter import special_retention as sp
from knowledgecenter import special_runtime as live
from knowledgecenter.special_runtime import probe as invoke_probe


def sha(data):
    return hashlib.sha256(data).hexdigest()


def image(n):
    return "sha256:" + sha(str(n).encode())


def save(p, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    p.chmod(0o600)
    return p


def stamp(t):
    return t.strftime(bk.STAMP)


def module(path):
    spec = importlib.util.spec_from_file_location("special_test", path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


class Lab:
    def __init__(self, root, monkeypatch):
        self.root = root.resolve()
        self.private = self.root / "private"
        self.reports = self.root / "reports"
        self.local = self.root / "backups"
        self.remote = self.root / "mounted-backups"
        self.source = self.root / "mounted-originals"
        for p in (self.private, self.reports, self.local, self.remote, self.source):
            p.mkdir(mode=0o700)
        self.start = dt.datetime.now(dt.UTC).replace(microsecond=0) + dt.timedelta(seconds=5)
        self.now = self.start + dt.timedelta(days=30)
        self.db_time = stamp(self.start - dt.timedelta(minutes=5))
        self.deployments = {}
        self.config = {
            "KB_STORAGE_MODE": "nas",
            "KB_SOURCE_DIRECTORY": str(self.source),
            "KB_SOURCE_STORAGE_ID": "synthetic",
            "KB_NAS_BACKUP_DIRECTORY": str(self.remote),
            "KB_NAS_BACKUP_STORAGE_ID": "synthetic",
        }
        self.host = SimpleNamespace(
            ROOT=self.root,
            COMPOSE=["docker", "compose"],
            storage_configuration=lambda: dict(self.config),
            runner=self.runner,
        )
        self.pg = self.root / "data/postgres"
        self.db = self.private / ("dependencies-before-" + self.db_time)
        self.fix = self.private / ("dependency-permissions-before-" + self.db_time)
        self.nas = self.private / ("nas-rollback-" + self.db_time)
        self.old = self.root / "source"
        self.current = self.root / "data/postgres18"
        self.marker = "library/.kb-source-id"
        self.files = self.init_files()
        self.tags = {tag: image(tag) for tag in images.ACTIVE}
        self.tags[live.MODEL] = image(0)
        self.model(1)
        self.probed = []
        self.removed = []
        self.busy = set()
        self.refs = set()
        self.volumes = {self.current, self.source}
        self.mounts = set()
        self.calls = 0
        self.facts = dict(
            major=18,
            schema="0029",
            source_version=1,
            filesystem=True,
            original_root=True,
            destination="nas",
            version=2,
            days=[(self.now - dt.timedelta(days=i, minutes=5)).isoformat() for i in range(30)],
        )
        self.catalog = dict(version=2, upgrades={}, pins=[], files={}, nas=bk._hash("synthetic"))
        self.new_full(1)
        self.ready = True
        monkeypatch.setattr(sp, "_now", lambda: self.now)
        monkeypatch.setattr(live, "observe", self.observe)
        monkeypatch.setattr(live, "probe", lambda rt, model: self.probed.append(model["previous"]))
        monkeypatch.setattr(images, "docker", self.docker)
        monkeypatch.setattr(files, "mounts", lambda: self.mounts)
        for m in (live, migrations, bk):
            monkeypatch.setattr(m, "require_nas_mount", self.mounted)

    def init_files(self):
        save(self.pg / "PG_VERSION", b"17\n")
        save(self.pg / "global/pg_control")
        save(self.pg / "base/1234/5678", b"inactive")
        save(self.current / "18/docker/PG_VERSION", b"18\n")
        pg = dict(
            status="success",
            phase="complete",
            finished_at=self.start.isoformat(),
            stage=str(self.db),
            postgres_version="18.6",
            writers_started=True,
            data_and_permissions_identical=True,
        )
        perm = dict(status="success", completed_at=self.start.isoformat(), stage=str(self.fix))
        for p, j, label in [
            (self.db, pg, "dependency-upgrade.json"),
            (self.fix, perm, "dependency-permissions-update.json"),
        ]:
            p.mkdir(mode=0o700)
            save(p / "app.tar.gz")
            bk.write_json(p / "report.json", j)
            bk.write_json(self.reports / label, j)
        for n in ["postgres.dump", "roles.sql", "fingerprint-before.json", "fingerprint-after.json"]:
            save(self.db / n)
        save(self.nas / "app/pyproject.toml")
        save(self.nas / "app/deploy/compose.yml")
        save(self.nas / "compose.env")
        for p in self.old, self.source:
            save(p / self.marker, b"synthetic")
        bk.write_json(
            self.nas / "source-manifest.json",
            dict(files={self.marker: dict(bytes=9, sha256=sha(b"synthetic"))}, directories=["library"]),
        )
        bk.write_json(
            self.reports / "nas-cutover.json",
            dict(
                status="success",
                completed_at=self.start.isoformat(),
                rollback_directory=str(self.nas),
                boot_activation_verified=True,
                local_originals_preserved=True,
                files_verified=1,
                bytes_verified=9,
                old_images={},
            ),
        )
        return [self.pg, self.db, self.fix, self.nas, self.old]

    def model(self, n):
        at = self.start + dt.timedelta(hours=n)
        tag = "knowledgecenter/models:rollback-runtime-" + stamp(at)
        self.tags[tag] = self.tags[live.MODEL]
        self.tags[live.MODEL] = image(n)
        r = dict(
            rollback_tag=tag, previous_image=self.tags[tag], current_image=image(n), updated_at=at.isoformat()
        )
        if n > 1:
            r["status"] = "success"
        bk.write_json(self.reports / f"model-update-{n}.json", r)
        self.deployments[n] = tag
        return tag

    def new_full(self, n):
        when = self.now - dt.timedelta(minutes=30 - n)
        name = f"full-{stamp(when)}-{n:08x}.kcb"
        data = io.BytesIO()
        key = X25519PrivateKey.generate().public_key().public_bytes_raw()
        backup_crypto.encrypt(io.BytesIO(b"full"), data, key)
        payload = data.getvalue()
        for p in self.local, self.remote:
            save(p / name, payload)
        self.catalog["files"][name] = sha(payload)
        bk.write_json(self.private / "backup-retention.json", self.catalog)
        self.facts.update(full=name, completed=(when + dt.timedelta(seconds=1)).isoformat())
        self.receipt = dict(
            format="current-drill-v1",
            sha256=sha(payload),
            major=18,
            schema="0029",
            completed_at=(when + dt.timedelta(seconds=2)).isoformat(),
            storage="filesystem",
            verified=list(drill.CHECKS),
        )

    def mounted(self, path, identity):
        if path not in (self.source, self.remote) or identity != "synthetic" or not self.ready:
            raise OSError("offline")

    def observe(self, cmd):
        rt = live.Runtime(
            images.Images(dict(self.tags), set(self.busy) | {self.tags[live.MODEL]}, set(self.refs)),
            set(self.volumes),
            {
                "postgres": {"bindings": {"/var/lib/postgresql": str(self.current)}},
                **{k: {"bindings": {"/data/source": str(self.source)}} for k in ("kb-service", "kb-worker")},
            },
            self.root / "model",
            "a" * 40,
        )
        return rt

    def runner(self, name, *args):
        assert name == "special-facts"
        self.calls += 1
        return dict(self.facts)

    def docker(self, *args):
        if args[:2] == ("image", "ls"):
            return [f"{k} {v}" for k, v in self.tags.items()]
        if args[0] == "ps":
            return []
        if args[:2] == ("image", "inspect"):
            return [self.tags[args[-1]]]
        assert args[:3] == ("image", "rm", "--no-prune")
        tag = args[-1]
        assert tag not in images.ACTIVE | {live.MODEL}
        self.removed.append(tag)
        del self.tags[tag]
        return []

    def preview(self, **opts):
        return sp.manage(self.host, **opts)

    def apply(self, **opts):
        plan = self.preview(**opts)
        return sp.manage(self.host, expected=plan["fingerprint"], **opts)

    def auto(self):
        return sp.manage(self.host, automatic=True)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


def test_preview_staged_acceptance_and_actual_host_rotation(lab, monkeypatch):
    assert sp.enabled(lab.root)
    assert lab.preview()["awaiting"] == 3
    assert not (lab.root / sp.STATE).exists() and not (lab.root / sp.REPORT).exists()
    lab.auto()
    assert files.record(lab.root / sp.REPORT)["status"] == "review"
    plan = lab.apply(receipt=lab.receipt, defer=True)
    assert plan["models"] == 1 and plan["migrations"] == 3 and plan["directories"] == 5
    assert lab.probed == [image(0)] and all(p.exists() for p in lab.files)
    assert files.record(lab.root / sp.REPORT)["approved"] == 3
    host = module("deploy/backup.py")
    for k, v in vars(lab.host).items():
        monkeypatch.setattr(host, k, v)
    monkeypatch.setattr(bk, "rotate", lambda *args, **kwargs: {"server_removed": 0})
    host.retain(lab.local / "database.kcb", "nas", lab.config, None)
    assert files.record(lab.root / sp.REPORT)["directories"] == 5
    assert files.record(lab.local / "retention.json")["special_required"] is True
    assert all(not p.exists() for p in lab.files) and not list(lab.private.glob(".retiring-*"))
    assert (lab.source / lab.marker).read_bytes() == b"synthetic"
    assert (lab.current / "18/docker/PG_VERSION").read_text().strip() == "18"
    assert (lab.remote / lab.facts["full"]).read_bytes() == (lab.local / lab.facts["full"]).read_bytes()
    catalog = sp._state(lab.root)
    assert set(catalog["retired"]) == set(migrations.RULES)
    assert catalog["retiring"] is None and catalog["approval"] is None
    assert lab.auto()["directories"] == lab.preview()["migrations"] == 0
    assert lab.probed == [image(0)]
    assert not lab.removed


@pytest.mark.parametrize(
    "fault",
    [
        "early",
        "offline_days",
        "same_day",
        "new_full",
        "damaged",
        "wrong_destination",
        "schema",
        "wrong_full",
        "bad_storage",
        "future",
        "old_time",
        "missing_check",
        "new_original",
        "nas_changed",
        "nas_down",
        "symlink",
        "hardlink",
        "nested_mount",
        "container",
        "active_db",
        "postmaster",
        "unknown_file",
        "old_config",
        "missing_migration",
        "status",
        "unverified",
        "unexpected_stage",
        "pg_hash",
        "partial_export",
        "partial_app",
    ],
)
def test_evidence_or_inventory_fault_is_nondestructive(lab, fault):
    evidence = dict(lab.receipt)
    if fault == "early":
        lab.now -= dt.timedelta(seconds=1)
    if fault == "offline_days":
        lab.facts["days"] = lab.facts["days"][:29]
    if fault == "same_day":
        lab.facts["days"] = [lab.now.isoformat()] * 35
    if fault == "new_full":
        lab.new_full(2)
    if fault == "damaged":
        save(lab.remote / lab.facts["full"], b"changed")
    if fault == "wrong_destination":
        lab.config["KB_NAS_BACKUP_STORAGE_ID"] = "other"
    if fault == "schema":
        evidence["schema"] = "0028"
    if fault == "wrong_full":
        evidence["sha256"] = "0" * 64
    if fault == "bad_storage":
        evidence["storage"] = "object"
    if fault == "future":
        evidence["completed_at"] = (lab.now + dt.timedelta(minutes=3)).isoformat()
    if fault == "old_time":
        evidence["completed_at"] = lab.start.isoformat()
    if fault == "missing_check":
        evidence["verified"] = list(drill.CHECKS[:-1])
    if fault == "new_original":
        save(lab.old / "surprise")
    if fault == "nas_changed":
        save(lab.source / lab.marker, b"different")
    if fault == "nas_down":
        lab.ready = False
    if fault == "symlink":
        (lab.pg / "base/link").symlink_to(lab.current)
    if fault == "hardlink":
        os.link(lab.source / lab.marker, lab.pg / "base/link")
    if fault == "nested_mount":
        lab.mounts.add(lab.pg / "base")
    if fault == "container":
        lab.volumes.add(lab.old)
    if fault == "active_db":
        save(lab.current / "18/docker/PG_VERSION", b"17")
    if fault == "postmaster":
        save(lab.pg / "postmaster.pid")
    if fault == "unknown_file":
        save(lab.fix / "new.sql")
    if fault == "old_config":
        lab.config["KB_STORAGE_MODE"] = "local-pilot"
    if fault == "missing_migration":
        (lab.reports / "nas-cutover.json").unlink()
    if fault in ("status", "unverified", "unexpected_stage"):
        p = lab.reports / "dependency-upgrade.json"
        row = files.record(p)
        row.update(
            {
                "status": {"status": "failed"},
                "unverified": {"data_and_permissions_identical": False},
                "unexpected_stage": {"stage": str(lab.current)},
            }[fault]
        )
        bk.write_json(p, row)
    if fault == "pg_hash":
        save(lab.db / "fingerprint-before.json", b"changed")
    if fault == "partial_export":
        (lab.db / "roles.sql").unlink()
    if fault == "partial_app":
        bk.write_json(
            lab.private / "rollback-retention.json",
            dict(version=1, kept={"20260101T000000Z": {}}, retiring={"tags": {}}),
        )
    if fault in ["early", "offline_days", "same_day"]:
        assert lab.apply(receipt=evidence)["observing"] == 3
    else:
        with pytest.raises((ValueError, OSError, KeyError)):
            lab.apply(receipt=evidence)
    assert all(p.exists() for p in lab.files) and not lab.removed


def test_distinct_days_and_independent_windows(lab):
    later = lab.start + dt.timedelta(hours=8)
    file = lab.reports / "nas-cutover.json"
    bk.write_json(file, dict(files.record(file), completed_at=later.isoformat()))
    r = lab.apply(receipt=lab.receipt)
    assert (r["observing"], r["migrations"]) == (1, 2)
    assert lab.old.exists() and lab.nas.exists() and not lab.pg.exists()
    lab.now += dt.timedelta(days=1)
    lab.facts["days"] = [(lab.now - dt.timedelta(days=i)).isoformat() for i in range(30)]
    lab.new_full(2)
    assert lab.auto()["awaiting"] == 1
    assert lab.apply(receipt=lab.receipt)["migrations"] == 1
    assert not lab.old.exists() and not lab.nas.exists()


def test_staged_receipt_never_follows_another_backup(lab):
    lab.apply(receipt=lab.receipt, defer=True)
    lab.new_full(2)
    assert lab.auto()["awaiting"] == 3 and all(p.exists() for p in lab.files)
    assert lab.apply(receipt=lab.receipt)["directories"] == 5


def test_staged_receipt_is_bound_to_approved_inventory(lab):
    lab.apply(receipt=lab.receipt, defer=True)
    save(lab.db / "roles.sql", b"replacement")
    with pytest.raises(ValueError):
        lab.auto()
    assert all(p.exists() for p in lab.files)
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"


def test_preview_changes_and_explicit_approval(lab):
    plan = lab.preview(receipt=lab.receipt)
    assert not lab.probed and not lab.removed
    lab.tags["knowledgecenter/service:other"] = image(23)
    with pytest.raises(ValueError, match="preview_changed"):
        sp.manage(lab.host, expected=plan["fingerprint"], receipt=lab.receipt)
    assert not (lab.root / sp.STATE).exists()
    assert all(p.exists() for p in lab.files)
    assert lab.apply()["awaiting"] == 3
    assert lab.auto()["awaiting"] == 3
    assert all(p.exists() for p in lab.files)
    assert lab.apply(receipt=lab.receipt)["migrations"] == 3
    with pytest.raises(ValueError):
        sp.manage(lab.host, expected=plan["fingerprint"], receipt=lab.receipt)
    assert lab.auto()["migrations"] == 0


@pytest.mark.parametrize("stop", ["move", "staged", "first_file", "all_files"])
def test_interruption_never_replays_and_manual_preview_sees_only_remaining(lab, monkeypatch, stop):
    moved = files.move
    removed = files.remove
    count = 0

    def once(*args):
        nonlocal count
        if stop == "move":
            moved(*args)
        elif stop == "first_file":
            os.unlink(args[0] / "PG_VERSION")
        elif stop == "all_files":
            removed(*args)
            count += 1
            if count < 5:
                return
        raise OSError("interruption")

    with monkeypatch.context() as faults:
        faults.setattr(files, "move" if stop == "move" else "remove", once)
        with pytest.raises(OSError, match="interruption"):
            lab.apply(receipt=lab.receipt)
    assert sp._state(lab.root)["retiring"]
    with pytest.raises(ValueError, match="interrupted"):
        lab.auto()
    with pytest.raises(ValueError, match="interrupted"):
        lab.preview()
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"
    plan = lab.apply(resume=True)
    assert plan["resume"] and plan["directories"] == (0 if stop == "all_files" else 5)
    assert not any(p.exists() for p in lab.files)
    assert lab.preview()["migrations"] == 0


def test_unapproved_file_in_interrupted_batch_is_never_removed(lab, monkeypatch):
    def fault(path, expected):
        save(path / "unrelated")
        raise RuntimeError("stop")

    monkeypatch.setattr(files, "remove", fault)
    with pytest.raises(RuntimeError):
        lab.apply(receipt=lab.receipt)
    with pytest.raises(ValueError, match="interrupted_material_changed"):
        lab.apply(resume=True)
    assert len(list(lab.private.glob(".retiring-*/unrelated"))) == 1


def test_atomic_directory_switch_and_identity_check(lab, monkeypatch):
    def offline(*args):
        move(*args)
        lab.ready = False

    move = files.move
    monkeypatch.setattr(files, "move", offline)
    with pytest.raises(OSError):
        lab.apply(receipt=lab.receipt)
    assert all((p / "PG_VERSION").exists() for p in lab.private.glob(".retiring-pg17-*"))
    assert sp._state(lab.root)["retiring"]
    lab.ready = True
    save(lab.pg / "unexpected")
    with pytest.raises(ValueError):
        lab.apply(resume=True)
    assert (lab.pg / "unexpected").read_bytes() == b"x"


def test_model_verification_and_one_previous_automatic_across_updates(lab):
    lab.apply(receipt=lab.receipt)
    assert lab.probed == [image(0)]
    unrelated = "knowledgecenter/models:published"
    lab.tags[unrelated] = image(0)
    for n in range(2, 9):
        tag = lab.model(n)
        result = lab.auto()
        assert result["models"] == result["model_tags"] == 1
        assert lab.removed[-1] == lab.deployments[n - 1]
        assert sp._state(lab.root)["model"]["tag"] == tag
        assert lab.probed[-1] == image(n - 1)
        assert lab.tags[tag] == image(n - 1) and lab.tags[live.MODEL] == image(n)
        assert lab.tags[unrelated] == image(0) and lab.auto()["model_tags"] == 0
    assert len(lab.probed) == 8 and len(lab.removed) == 7


@pytest.mark.parametrize(
    "fault",
    [
        "old_missing",
        "wrong_id",
        "failed",
        "current",
        "broken_chain",
        "unregistered",
        "future",
        "stopped",
        "used",
        "probe",
        "retag",
        "legacy",
    ],
)
def test_model_anomaly_keeps_fallback(lab, monkeypatch, fault):
    lab.apply(receipt=lab.receipt)
    previous = lab.deployments[1]
    new = lab.model(2)
    path = lab.reports / "model-update-2.json"
    row = files.record(path)
    if fault == "old_missing":
        del lab.tags[new]
    if fault == "wrong_id":
        lab.tags[new] = image(827)
    if fault == "failed":
        row["status"] = "failed"
    if fault == "current":
        lab.tags[live.MODEL] = image(99)
    if fault == "broken_chain":
        row["previous_image"] = lab.tags[new] = image(837)
    if fault == "unregistered":
        lab.tags["knowledgecenter/models:rollback-untrusted"] = image(505)
    if fault == "future":
        row["updated_at"] = (lab.now + dt.timedelta(days=1)).isoformat()
    if fault == "stopped":
        lab.refs.add(previous)
    if fault == "used":
        lab.busy.add(lab.tags[previous])
    if fault == "probe":

        def fail(*args):
            raise RuntimeError("failed inference")

        monkeypatch.setattr(live, "probe", fail)
    if fault == "retag":
        monkeypatch.setattr(live, "probe", lambda *a: lab.tags.update({new: image(536)}))
    if fault == "legacy":
        row.pop("status")
    bk.write_json(path, row)
    with pytest.raises((ValueError, RuntimeError)):
        lab.auto()
    assert not lab.removed and previous in lab.tags
    assert sp._state(lab.root)["model"]["tag"] == previous
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"


def test_lost_docker_reply_requires_reconciliation(lab, monkeypatch):
    lab.apply(receipt=lab.receipt)
    lab.model(2)

    def lost(*args):
        result = lab.docker(*args)
        if args[:2] == ("image", "rm"):
            raise RuntimeError("lost")
        return result

    monkeypatch.setattr(images, "docker", lost)
    with pytest.raises(RuntimeError, match="lost"):
        lab.auto()
    with pytest.raises(ValueError):
        lab.auto()
    assert not lab.apply(resume=True)["model_tags"]
    assert lab.removed == [lab.deployments[1]]
    assert lab.auto()["model_tags"] == 0


def test_only_bound_migration_tags_can_be_removed(lab):
    tag = "knowledgecenter/service:nas-rollback-" + lab.db_time
    lab.tags[tag] = image("old-service")
    with pytest.raises(ValueError):
        lab.apply(receipt=lab.receipt)
    path = lab.reports / "nas-cutover.json"
    bk.write_json(path, dict(files.record(path), old_images={"knowledgecenter/service:0.1.0": lab.tags[tag]}))
    lab.refs.add(tag)
    with pytest.raises(ValueError):
        lab.apply(receipt=lab.receipt)
    lab.refs.clear()
    assert lab.apply(receipt=lab.receipt)["migration_tags"] == 1
    assert lab.removed == [tag]


def test_model_probe_uses_only_verified_id_and_read_only_weights(lab, monkeypatch):
    # The real argument builder is exercised independently of the fake in-memory enrollment probe.
    def run(args, **kwargs):
        assert args[args.index("--network") + 1] == "none"
        assert args[args.index("--pull") + 1] == "never" and "--read-only" in args
        assert args[args.index("--mount") + 1].endswith("dst=/model,readonly")
        assert args[-3] == image(0) and "--rm" in args and "--cap-drop" in args
        return SimpleNamespace(stdout=b"verified\n")

    monkeypatch.setattr(subprocess, "run", run)
    model = dict(tag=lab.deployments[1], previous=image(0))
    invoke_probe(lab.observe(None), model)
    with pytest.raises(ValueError):
        invoke_probe(lab.observe(None), dict(model, previous=image(626)))


def test_probe_timeout_only_stops_its_own_helper(lab, monkeypatch):
    captured = []
    holder = []

    def timeout(args, **kwargs):
        holder.append(args[args.index("--label") + 1])
        raise subprocess.TimeoutExpired(args, 480)

    def docker(*args):
        captured.append(args)
        return ["f" * 64]

    monkeypatch.setattr(subprocess, "run", timeout)
    monkeypatch.setattr(images, "docker", docker)
    with pytest.raises(subprocess.TimeoutExpired):
        invoke_probe(lab.observe(None), dict(tag=lab.deployments[1], previous=image(0)))
    assert holder[0].startswith("io.knowledgecenter.model-probe=")
    assert captured == [
        ("ps", "--no-trunc", "-q", "--filter", "label=" + holder[0]),
        ("container", "stop", "--time", "5", "f" * 64),
    ]


def test_actual_docker_metadata_guard_and_unhealthy_runtime(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    folder = root / "weights"
    folder.mkdir()
    bk.write_json(folder / "manifest.json", {"revision": "a" * 40})
    services = ("kb-models", "postgres", "kb-service", "kb-worker", "qdrant")
    ct = {role: sha(role.encode()) for role in services}
    labels = [
        live.MODEL,
        "postgres:active",
        "knowledgecenter/service:0.1.0",
        "knowledgecenter/worker:0.1.0",
        "qdrant/qdrant:active",
    ]
    mapping = dict(zip(services, labels))
    bad = False

    def fake(*args):
        if args[0] == "compose":
            return [ct[args[-1]]]
        if args[0] == "image":
            return [f"{k} {image(k)}" for k in labels]
        if args[0] == "ps":
            return list(ct.values())
        fmt = args[3]
        if ".Config.Image" in fmt:
            return [f"{image(k)} {k}" for k in labels]
        assert 'index .State "Health"' in fmt
        reply = []
        for role, tag in mapping.items():
            health = "none" if role in ("kb-worker", "qdrant") else "healthy"
            if bad and role == "kb-models":
                health = "unhealthy"
            mounts = (
                []
                if role != "kb-models"
                else [dict(Destination="/model", Source=str(folder), Type="bind", RW=False)]
            )
            reply.append(f"{ct[role]} {image(tag)} true {health} {json.dumps(mounts)}")
        return reply

    monkeypatch.setattr(images, "docker", fake)
    assert live.observe(["docker", "compose"]).model_root == folder
    bad = True
    with pytest.raises(ValueError, match="unhealthy"):
        live.observe(["docker", "compose"])


def test_receipt_written_only_for_authenticated_current_data_and_successful_teardown(tmp_path):
    p = save(tmp_path / "current.kcb")
    tmp_path.chmod(0o700)
    out = tmp_path / "receipt.json"
    manifest = dict(
        kind="full",
        checkpoint_id="private",
        schema_revision="0029",
        storage_mode="filesystem",
        postgres_major=18,
    )
    report = dict(
        status="success",
        phase="complete",
        environment="isolated-local",
        vault_plaintext_accessed=False,
        source_postgres_major=18,
        restored_postgres_major=18,
        checkpoint_id="private",
        storage_mode_in_checkpoint="filesystem",
        libraries_verified=2,
        originals_verified=1,
        active_vectors_verified=10,
        **dict.fromkeys(drill.CHECKS, True),
    )
    for option in [
        dict(status="failed"),
        dict(vault_plaintext_accessed=True),
        dict(source_postgres_major=17),
        dict(checkpoint_id="different"),
        *[{k: False} for k in drill.CHECKS],
    ]:
        with pytest.raises(ValueError):
            drill.issue(out, p, sha(b"x"), manifest, {**report, **option})
        assert not out.exists()
    with pytest.raises(ValueError):
        drill.issue(out, p, sha(b"changed"), manifest, report)
    drill.issue(out, p, sha(b"x"), manifest, report)
    receipt = files.record(out, private=True)
    drill.check_receipt(receipt)
    assert receipt["sha256"] == sha(b"x") and "private" not in out.read_text()
    assert not receipt.keys() & {"checkpoint_id", "temporary_names", "libraries_verified"}
    with pytest.raises(FileExistsError):
        drill.issue(out, p, sha(b"x"), manifest, report)


def test_admin_cli_and_recording_a_new_model_switch(lab, monkeypatch, capsys):
    cli = module("tools/ops/manage_special_retention.py")
    save(lab.root / "app/deploy/backup.py", b"from fake_host import *\n")
    save(lab.private / "backup.lock")
    monkeypatch.setitem(sys.modules, "fake_host", lab.host)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["cli", "--root", str(lab.root), *args])
        cli.main()
        return json.loads(capsys.readouterr().out)

    with pytest.raises(ValueError, match="private_receipt"):
        run("--receipt", str(lab.reports / "dependency-upgrade.json"))
    receipt = lab.private / "offline.json"
    bk.write_json(receipt, lab.receipt)
    args = ("--receipt", str(receipt), "--defer")
    review = run(*args)
    assert not review["applied"] and review["migrations"] == 3
    assert run(*args, "--apply", review["fingerprint"])["applied"]
    assert lab.auto()["migrations"] == 3
    tag = "knowledgecenter/models:rollback-" + stamp(lab.now)
    lab.tags[tag] = lab.tags[live.MODEL]
    lab.tags[live.MODEL] = image(2)
    with pytest.raises(SystemExit):
        run("--record-model", tag, "--resume")
    capsys.readouterr()
    assert run("--record-model", tag) == {"recorded": True}
    path = lab.reports / ("model-update-" + stamp(lab.now) + ".json")
    row = files.record(path, private=True)
    assert row["previous_image"] == image(1) and row["current_image"] == image(2)
    assert row["status"] == "success" and row["rollback_tag"] == tag and not lab.removed
    with pytest.raises(ValueError):
        run("--record-model", tag)
    assert files.record(path) == row and lab.auto()["model_tags"] == 1
    assert lab.probed == [image(0), image(1)] and run()["model_tags"] == 0


def test_missing_state_or_changed_journal_never_reenrolls(lab):
    lab.apply(receipt=lab.receipt, defer=True)
    path = lab.root / sp.STATE
    state = files.record(path, private=True)
    state["approval"]["events"].pop("nas")
    bk.write_json(path, state)
    with pytest.raises(ValueError, match="corrupt"):
        lab.auto()
    path.unlink()
    (lab.root / sp.REPORT).unlink()
    assert sp.enabled(lab.root)
    with pytest.raises(ValueError, match="missing"):
        lab.auto()
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"
    with pytest.raises(ValueError, match="missing"):
        lab.apply(receipt=lab.receipt)
    assert all(p.exists() for p in lab.files)


def test_first_review_never_refreshes_until_admin_enrollment(lab):
    lab.auto()
    path = lab.root / sp.REPORT
    first = files.record(path)
    lab.auto()
    assert first == files.record(path)
    assert not (lab.root / sp.STATE).exists()


def test_oversized_journal_rejected_before_any_moves(lab, monkeypatch):
    lab.apply(receipt=lab.receipt, defer=True)
    path = lab.root / sp.STATE
    saved = path.read_bytes()
    monkeypatch.setattr(files, "MAX_RECORD", len(saved) + 20)
    with pytest.raises(ValueError, match="oversized_special_state"):
        lab.auto()
    assert saved == path.read_bytes()
    assert all(p.exists() for p in lab.files)
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"


def test_missing_material_during_observation_is_an_error(lab):
    lab.facts["days"].pop()
    assert lab.apply()["observing"] == 3
    lab.pg.rename(lab.root / "temporarily-moved")
    with pytest.raises(ValueError, match="missing_migration_material"):
        lab.auto()
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"


def test_model_manifest_change_requires_another_inference(lab, monkeypatch):
    lab.apply(receipt=lab.receipt)

    def changed(cmd):
        rt = lab.observe(cmd)
        rt.manifest_hash = "f" * 64
        return rt

    monkeypatch.setattr(live, "observe", changed)
    assert lab.auto()["model_tags"] == lab.auto()["model_tags"] == 0
    assert lab.probed == [image(0)] * 2


def test_new_container_mount_during_retirement_stops_next_tree(lab, monkeypatch):
    remove = files.remove
    removed = []

    def after_first(stage, expected):
        remove(stage, expected)
        removed.append(stage)
        lab.volumes.add(next(lab.private.glob(".retiring-*")))

    monkeypatch.setattr(files, "remove", after_first)
    with pytest.raises(ValueError, match="referenced"):
        lab.apply(receipt=lab.receipt)
    assert len(removed) == 1 and len(list(lab.private.glob(".retiring-*"))) == 4
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"


def test_special_failure_does_not_rewrite_successful_backup(lab, monkeypatch, capsys):
    lab.apply(receipt=lab.receipt, defer=True)
    host = module("deploy/backup.py")
    for k, v in vars(lab.host).items():
        monkeypatch.setattr(host, k, v)
    monkeypatch.setattr(bk, "rotate", lambda *args, **options: {"server_removed": 0})
    save(lab.nas / "app/unexpected")
    with pytest.raises(SystemExit):
        host.retain(lab.local / "database.kcb", "nas", lab.config, None)
    assert capsys.readouterr().err.strip() == "special_retention_failed"
    assert files.record(lab.local / "retention.json")["status"] == "success"
    assert files.record(lab.root / sp.REPORT)["status"] == "failed"
    assert all(p.exists() for p in lab.files)
