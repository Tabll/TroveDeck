"""Synthetic host-only rollback fixtures. All Docker mutations are scoped to an in-memory tag map."""

import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import tarfile

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from knowledgecenter import backup_crypto
from knowledgecenter import backup_retention as backups
from knowledgecenter import rollback_images as images
from knowledgecenter import rollback_retention as app

CATALOG = "private/backup-retention.json"
OLD = "knowledgecenter/service:before-web-aabbccddeeff"
OTHER = "knowledgecenter/service:release-aabbccddeeff"
REV = ["aabbccddeeff"]


def image(text):
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def load(path):
    spec = importlib.util.spec_from_file_location("synthetic_host", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source(path, content):
    with tarfile.open(path, "w:gz") as bundle:
        for name in ["pyproject.toml", "uv.lock", "deploy/compose.yml", "src/knowledgecenter/__init__.py"]:
            member = tarfile.TarInfo("app/" + name)
            member.size = len(content)
            bundle.addfile(member, io.BytesIO(content))
    path.chmod(0o600)
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Lab:
    def __init__(self, root):
        self.root = root
        self.private = root / "private"
        self.local = root / "backups"
        self.remote = root / "nas"
        for d in (self.private, self.local, self.remote):
            d.mkdir(mode=0o700)
        self.now = dt.datetime.now(dt.UTC).replace(microsecond=0)
        self.tags = {tag: image(tag) for tag in images.ACTIVE}
        self.used = {}
        self.calls = []
        self.stamps = []
        self.config = {"KB_NAS_BACKUP_DIRECTORY": str(self.remote), "KB_NAS_BACKUP_STORAGE_ID": "synthetic"}
        self.catalog = dict(version=2, files={}, pins=[], upgrades={}, nas=backups._hash("synthetic"))
        self.data = io.BytesIO()
        key = X25519PrivateKey.generate()
        backup_crypto.encrypt(io.BytesIO(b"synthetic SQL"), self.data, key.public_key().public_bytes_raw())
        self.mount_ok = True
        self.fail = None

    def docker(self, *args):
        if args[:2] == ("image", "ls"):
            return [f"{tag} {digest}" for tag, digest in self.tags.items()]
        if args[0] == "ps":
            return ["a" * 64] if self.used else []
        if args[:2] == ("container", "inspect"):
            return [f"{digest} {tag}" for tag, digest in self.used.items()]
        tag = args[-1]
        if args[:2] == ("image", "inspect"):
            return [self.tags[tag]]
        assert args == ("image", "rm", "--no-prune", tag)
        assert tag not in images.ACTIVE and tag in self.tags
        if self.fail:
            self.fail(self, tag)
        self.calls.append(tag)
        del self.tags[tag]
        return []

    def mount(self, path, identity):
        if path != self.remote or identity != "synthetic" or not self.mount_ok:
            raise OSError("synthetic_mount_failure")

    def checkpoint(self, index, kind="full"):
        when = self.now - dt.timedelta(minutes=55 - index)
        name = f"{kind}-{when.strftime(backups.STAMP)}-{index:08x}.kcb"
        data = self.data.getvalue()
        for d in self.local, self.remote:
            (d / name).write_bytes(data)
        self.catalog["files"][name] = hashlib.sha256(data).hexdigest()
        return name

    def add(self, index, *, receipt=True, legacy=False, pair=True, name=None, pending=False):
        stamp = (self.now - dt.timedelta(minutes=54 - index)).strftime(backups.STAMP)
        self.stamps.append(stamp)
        material = {"source": source(self.private / app.archive(stamp), stamp.encode())}
        if pair:
            for role in images.ROLES:
                material[role] = self.tags[images.label(role, stamp)] = image(stamp + role)
        if receipt:
            name = name or self.checkpoint(index)
            record = dict(filename=name, sha256=self.catalog["files"][name])
            if not legacy:
                record.update(state="pending" if pending else "success")
                if not pending:
                    record["rollback"] = material
            backups.write_json(self.receipt(stamp), record)
        return stamp

    def receipt(self, stamp):
        return self.private / ("application-before-" + stamp + ".checkpoint")

    def save(self):
        backups.protect_receipts(self.root, self.catalog, self.now)
        backups.write_json(self.root / CATALOG, self.catalog)

    def preview(self, **kwargs):
        return app.plan(self.root, self.catalog, self.now, self.remote, "synthetic", **kwargs)

    def apply(self, preview, **kwargs):
        return app.apply(self.root, self.catalog, preview, self.now, self.remote, "synthetic", **kwargs)

    def verify(self):
        keep = set(self.stamps[-3:])
        assert {p.name for p in self.private.glob("*.tar.gz")} == {app.archive(s) for s in keep}
        assert set(app._state(self.root)["kept"]) == keep
        assert {tag for tag in self.tags if images.ROLLBACK.fullmatch(tag)} == {
            images.label(role, s) for s in keep for role in images.ROLES
        }


@pytest.fixture
def lab(tmp_path, monkeypatch):
    data = Lab(tmp_path)
    monkeypatch.setattr(images, "docker", data.docker)
    for module in (backups, app):
        monkeypatch.setattr(module, "require_nas_mount", data.mount)
    return data


@pytest.fixture
def populated(lab):
    for index in range(5):
        lab.add(index)
    lab.save()
    return lab


def test_reviewed_legacy_source_only_mixed_receipts_and_aliases(lab):
    special = {
        "knowledgecenter/models:rollback-20260801T000000Z": image("models"),
        "knowledgecenter/service:nas-rollback-20260801T000000Z": image("nas"),
        "knowledgecenter/worker:before-20260801T000000Z": image("deps"),
        "knowledgecenter/service:before-ops-123456789abc": image("other"),
        "another/service:rollback-20260801T000000Z": image("unrelated"),
        OTHER: image("alias"),
    }
    lab.tags.update(special)
    lab.tags[OLD] = lab.tags[OTHER]
    lab.add(0, receipt=False, pair=False)
    lab.add(1, receipt=False)
    historical = lab.add(2, receipt=False)
    name = lab.checkpoint(2)
    lab.catalog.update(pins=[name], upgrades={historical: name})
    lab.add(3, legacy=True)
    lab.add(4)
    lab.save()
    for name in (
        "nginx-before-test",
        "dependencies-before-synthetic",
        "other",
        "application-before-junk.tar.gz.tmp",
    ):
        (lab.private / name).touch()
    automatic = lab.preview(automatic=True)
    assert automatic.review and not any(automatic.remove.values())
    with pytest.raises(ValueError, match="manual_review"):
        lab.apply(automatic, automatic=True)
    options = dict(adopt=True, revisions=REV)
    preview = lab.preview(**options)
    assert not preview.review and preview.summary["tags_removed"] == 3
    assert preview.summary["archives_removed"] == 2 and preview.summary["legacy_tags"] == 1
    assert not lab.calls and not (lab.root / app.STATE).exists()
    lab.apply(preview, **options)
    lab.verify()
    assert all(lab.tags[k] == v for k, v in special.items())
    assert OLD not in lab.tags and (lab.private / "other").exists()
    assert not any(lab.preview(**options).remove.values())
    assert not lab.preview(automatic=True).review
    assert (lab.root / app.STATE).stat().st_mode & 0o777 == 0o600


def test_successive_upgrades_shared_checkpoint_duplicated_image_and_active_alias(lab):
    name = lab.checkpoint(0)
    for index in range(12):
        stamp = lab.add(index, name=name)
        alias = images.label("worker", stamp)
        real = "knowledgecenter/worker:0.1.0"
        lab.used[real] = lab.tags[alias] = lab.tags[real]
        receipt = json.loads(lab.receipt(stamp).read_bytes())
        receipt["rollback"]["worker"] = lab.tags[alias]
        backups.write_json(lab.receipt(stamp), receipt)
        lab.save()
        preview = lab.preview(automatic=True)
        assert preview.summary["upgrades"] == min(index + 1, 3)
        assert preview.summary["tags_removed"] == (2 if index >= 3 else 0)
        lab.apply(preview, automatic=True)
        lab.verify()
        assert lab.catalog["pins"] == [name]
        assert not any(lab.preview(automatic=True).remove.values())
    assert len(lab.calls) == 18


@pytest.mark.parametrize(
    "fault",
    [
        "lost_source",
        "symlink",
        "hardlink",
        "source_replaced",
        "invalid_gzip",
        "missing_image",
        "retag",
        "wrong_alias",
        "stopped_container",
        "container_alias",
        "missing_full",
        "corrupt_full",
        "wrong_mount",
        "receipt",
        "new_receipt",
        "catalog",
        "permissions",
        "retiring_source",
        "orphan",
    ],
)
def test_changed_preview_never_starts_deletion(populated, fault):
    lab = populated
    preview = lab.preview()
    kept = lab.stamps[-1]
    stale = lab.stamps[0]
    path = lab.private / app.archive(kept)
    tag = images.label("service", stale)
    name = lab.catalog["upgrades"][kept]
    if fault == "lost_source":
        path.unlink()
    elif fault == "symlink":
        path.unlink()
        path.symlink_to(lab.private / app.archive(stale))
    elif fault == "hardlink":
        os.link(path, lab.private / "other")
    elif fault == "source_replaced":
        source(path, b"replacement")
    elif fault == "invalid_gzip":
        path.write_bytes(path.read_bytes()[:-6])
    elif fault == "missing_image":
        del lab.tags[images.label("worker", kept)]
    elif fault == "retag":
        lab.tags[tag] = image("replaced")
    elif fault == "wrong_alias":
        lab.tags[OTHER] = lab.tags[tag]
    elif fault == "stopped_container":
        lab.used[tag] = lab.tags[tag]
    elif fault == "container_alias":
        lab.used["other"] = lab.tags[tag]
    elif fault == "missing_full":
        (lab.local / name).unlink()
    elif fault == "corrupt_full":
        (lab.remote / name).write_bytes(b"corrupt")
    elif fault == "wrong_mount":
        lab.mount_ok = False
    elif fault == "receipt":
        lab.receipt(kept).unlink()
    elif fault == "new_receipt":
        lab.add(5)
    elif fault == "catalog":
        backups.write_json(lab.root / CATALOG, {})
    elif fault == "permissions":
        path.chmod(0o644)
    elif fault == "retiring_source":
        source(lab.private / app.archive(stale), b"tampered")
    elif fault == "orphan":
        lab.tags[images.label("service", "20260901T121314Z")] = image("orphan")
    with pytest.raises((ValueError, OSError, EOFError, KeyError)):
        lab.apply(preview)
    assert not lab.calls and not (lab.root / app.STATE).exists()
    assert (lab.private / app.archive(stale)).exists()


@pytest.mark.parametrize("step", ["one_tag", "all_tags", "one_archive"])
def test_partial_cleanup_must_be_replanned_and_never_replayed(populated, monkeypatch, step):
    lab = populated
    preview = lab.preview(automatic=True)
    if step == "one_tag":

        def fail(data, _):
            if data.calls:
                raise OSError("injected")

        lab.fail = fail
    else:
        unlink = os.unlink

        def fail_source(name, **kwargs):
            if str(name).endswith(".tar.gz") and (step == "all_tags" or lab.stamps[1] in name):
                raise OSError("injected")
            return unlink(name, **kwargs)

        monkeypatch.setattr(os, "unlink", fail_source)
    with pytest.raises(OSError, match="injected"):
        lab.apply(preview, automatic=True)
    assert app._state(lab.root)["retiring"]
    with pytest.raises(ValueError, match="interrupted"):
        lab.preview(automatic=True)
    lab.fail = None
    if step != "one_tag":
        monkeypatch.setattr(os, "unlink", unlink)
    retry = lab.preview()
    assert retry.fingerprint != preview.fingerprint and retry.summary["resume"]
    assert retry.summary["archives_removed"] == (1 if step == "one_archive" else 2)
    lab.apply(retry)
    assert len(lab.calls) == len(set(lab.calls)) == 4
    assert not app._state(lab.root)["retiring"]
    lab.verify()


def test_daily_host_rotation_commits_backups_and_application_window_together(populated, monkeypatch):
    lab = populated
    host = load("deploy/backup.py")
    monkeypatch.setattr(host, "ROOT", lab.root)
    host.retain(lab.local / lab.checkpoint(6, "database"), "nas", lab.config, None)
    lab.verify()
    result = json.loads((lab.root / app.REPORT).read_bytes())
    assert result["status"] == "success" and result["tags_removed"] == 4
    assert not any(lab.preview(automatic=True).remove.values())
    state = app._state(lab.root)
    lab.catalog = backups.read_catalog(lab.root / CATALOG)
    stamp = lab.add(7)
    del lab.tags[images.label("worker", stamp)]
    with pytest.raises(SystemExit):
        host.retain(lab.local / lab.checkpoint(8, "database"), "nas", lab.config, None)
    assert json.loads((lab.root / app.REPORT).read_bytes())["status"] == "failed"
    assert app._state(lab.root) == state
    assert len(lab.calls) == 4
    assert set(backups.read_catalog(lab.root / CATALOG)["upgrades"]) == set(state["kept"])


def test_manage_confirm_is_single_use_and_bound_to_target_and_files(populated, monkeypatch):
    lab = populated
    cli = load("tools/ops/manage_rollback_retention.py")
    monkeypatch.setattr(cli.sys, "dont_write_bytecode", True)
    deploy = lab.root / "app/deploy"
    deploy.mkdir(parents=True)
    (deploy / "backup.py").write_text("""
import json
from pathlib import Path
ROOT = Path(__file__).parents[2]
def storage_configuration():
    return {"KB_NAS_BACKUP_DIRECTORY":str(ROOT/"nas"),"KB_NAS_BACKUP_STORAGE_ID":"synthetic"}
def rollback_target(catalog):
    return json.loads((ROOT/"target.json").read_bytes())
""")
    target = lab.root / "target.json"
    target.write_text(json.dumps(dict(mode="nas", version=1)))
    preview = cli.manage(lab.root)
    assert preview["archives_removed"] == 2 and not preview["applied"]
    assert not (lab.root / app.STATE).exists() and not (lab.root / app.REPORT).exists()
    assert not any(s in json.dumps(preview) for s in lab.stamps)
    target.write_text(json.dumps(dict(mode="nas", version=2)))
    with pytest.raises(ValueError, match="preview_changed"):
        cli.manage(lab.root, preview["fingerprint"])
    assert not lab.calls and not (lab.root / app.STATE).exists()
    assert json.loads((lab.root / app.REPORT).read_text())["status"] == "failed"
    second = cli.manage(lab.root)
    assert second["fingerprint"] != preview["fingerprint"]
    assert cli.manage(lab.root, second["fingerprint"])["applied"]
    lab.verify()
    assert cli.manage(lab.root)["tags_removed"] == 0
    with pytest.raises(ValueError, match="preview_changed"):
        cli.manage(lab.root, second["fingerprint"])


@pytest.mark.parametrize(
    "fault", ["no_alias", "referenced", "running", "bad_revision", "automatic", "not_adopting"]
)
def test_old_application_aliases_require_explicit_history_and_surviving_alias(populated, fault):
    lab = populated
    lab.tags[OLD] = lab.tags[OTHER] = image("before")
    if fault == "no_alias":
        del lab.tags[OTHER]
    if fault == "referenced":
        lab.used[OLD] = lab.tags[OLD]
    if fault == "running":
        lab.used[OTHER] = lab.tags[OLD]
    assert OLD not in lab.preview().remove["tags"]
    with pytest.raises(ValueError):
        lab.preview(
            adopt=fault != "not_adopting",
            revisions=REV if fault != "bad_revision" else ["*"],
            automatic=fault == "automatic",
        )
    assert not lab.calls


def test_failed_installation_excluded_and_reported_on_idle_poll(populated, monkeypatch):
    lab = populated
    host = load("deploy/backup.py")
    monkeypatch.setattr(host, "ROOT", lab.root)
    monkeypatch.setattr(host, "BACKUPS", lab.local)
    monkeypatch.setattr(host, "cleanup_helpers", lambda: None)
    monkeypatch.setattr(host.signal, "signal", lambda *_: None)
    monkeypatch.setattr(host.sys, "argv", ["backup.py", "--scheduled"])
    monkeypatch.setattr(host, "runner", lambda *a: {"job": None})
    lab.add(7, pending=True)
    host.main()
    assert json.loads((lab.root / app.REPORT).read_bytes())["status"] == "failed"
    with pytest.raises(ValueError, match="not_confirmed"):
        lab.preview()
    assert not lab.calls


@pytest.mark.parametrize("fault", ["disconnected", "archive_swap", "retag", "lost_ack", "new_container"])
def test_changes_during_docker_removal_leave_recovery_record(populated, fault):
    lab = populated

    def fail(data, tag):
        if data.calls:
            return
        if fault == "disconnected":
            data.mount_ok = False
        if fault == "archive_swap":
            source(lab.private / app.archive(lab.stamps[1]), b"changed")
        if fault == "retag":
            data.tags[images.label("worker", lab.stamps[0])] = image("replacement")
        if fault == "lost_ack":
            del data.tags[tag]
            raise TimeoutError()
        if fault == "new_container":
            next_tag = images.label("worker", lab.stamps[0])
            data.used[next_tag] = data.tags[next_tag]

    lab.fail = fail
    with pytest.raises((OSError, ValueError)):
        lab.apply(lab.preview())
    assert len(lab.calls) <= 1
    assert len(list(lab.private.glob("*.tar.gz"))) == 5
    assert app._state(lab.root)["retiring"]
    with pytest.raises(ValueError, match="interrupted"):
        lab.preview(automatic=True)
    if fault == "lost_ack":
        lab.fail = None
        assert lab.preview().summary["tags_removed"] == 3
        lab.apply(lab.preview())
        assert len(lab.calls) == 3
        lab.verify()


def test_application_failure_does_not_rewrite_encrypted_backup_result(populated, monkeypatch):
    host = load("deploy/backup.py")
    lab = populated
    monkeypatch.setattr(host, "ROOT", lab.root)

    def fail(*args):
        raise RuntimeError("synthetic-private-tag")

    lab.fail = fail
    with pytest.raises(SystemExit):
        host.retain(lab.local / lab.checkpoint(7, "database"), "nas", lab.config, None)
    assert json.loads((lab.local / "retention.json").read_bytes())["status"] == "success"
    summary = (lab.root / app.REPORT).read_text()
    assert "synthetic-private" not in summary and json.loads(summary)["status"] == "failed"
    assert len(list(lab.private.glob("*.tar.gz"))) == 5
