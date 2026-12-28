"""Outage detection from the service, independent of scheduled host execution."""

import datetime as dt
import json
import logging

import pytest

from knowledgecenter import backup_health, backup_jobs, backup_runner, error_reporting
from knowledgecenter.common import Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import BackupDestination, BackupJob, User

NOW = dt.datetime(2026, 11, 3, 6, 30, tzinfo=dt.UTC)
HEALTH = "/api/v1/storage/backup/health"


def job(db, kind, when, state="success", **kwargs):
    dest = backup_jobs.descriptor(backup_jobs.current(db))
    active = state in {"running", "queued"}
    row = BackupJob(
        kind=kind,
        state=state,
        destination=dest,
        created_at=when,
        started_at=None if state == "queued" else when,
        finished_at=None if active else when,
        **kwargs,
    )
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def host(user, monkeypatch, tmp_path):
    monkeypatch.setattr(settings(), "backup_root", tmp_path)
    monkeypatch.setattr(backup_health, "now", lambda: NOW)
    monkeypatch.setattr(backup_jobs, "now", lambda: NOW)
    (tmp_path / "heartbeat.json").write_text(json.dumps({"at": NOW.isoformat()}))
    return tmp_path


def test_gap_survives_recovery_and_hourly_success_does_not_mask_full_failure(client, host):
    with transaction() as db:
        job(db, "full", NOW - dt.timedelta(days=29))
        job(db, "full", NOW - dt.timedelta(minutes=30), "interrupted")
        job(db, "sync", NOW - dt.timedelta(minutes=20))
        job(db, "database", NOW - dt.timedelta(minutes=10))
    result = client.get(HEALTH)
    assert result.status_code == 200
    assert result.json()["alerts"] == ["full_failed", "full_overdue"]
    assert backup_health.check()["last_database_at"] == NOW - dt.timedelta(minutes=10)
    with transaction() as db:
        job(db, "full", NOW)
    health = backup_health.check()
    assert health["alerts"] == [] and health["last_database_at"] == NOW
    assert health["last_full_gap"] == {"start": NOW - dt.timedelta(days=29), "end": NOW, "hours": 696}
    assert client.get("/api/v1/storage").json()["backup"]["health"]["last_full_gap"]["hours"] == 696
    with transaction() as db:
        target = db.get(BackupDestination, "checkpoints")
        assert backup_health.summary(db, target, NOW + dt.timedelta(days=91))["last_full_gap"] is None
        target.version += 1
    assert backup_health.check()["alerts"] == ["database_overdue", "full_overdue"]
    assert backup_health.check()["last_full_gap"] is None


def test_timeout_boundaries_and_privacy(host, client, user):
    pulse = host / "heartbeat.json"
    pulse.write_text(json.dumps({"at": (NOW - dt.timedelta(minutes=5)).isoformat()}))
    with transaction() as db:
        job(db, "full", NOW - dt.timedelta(hours=26))
        job(db, "database", NOW - dt.timedelta(hours=2))
        job(db, "sync", NOW, result={"path": "synthetic-private-path"})
        target = backup_jobs.current(db)
        assert backup_health.summary(db, target, NOW)["alerts"] == []
        assert backup_health.summary(db, target, NOW + dt.timedelta(seconds=1))["alerts"] == [
            "database_overdue",
            "full_overdue",
            "timer_stale",
        ]
    (host / "retention.json").write_text(
        json.dumps(
            {"status": "success", "at": NOW.isoformat(), "server_removed": 5, "private": "synthetic-private"}
        )
    )
    result = client.get(HEALTH)
    assert "synthetic-private" not in result.text
    assert result.json()["retention"]["server_removed"] == 5
    assert "namespace" not in result.text and "checkpoint_id" not in result.text
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.get(HEALTH).status_code == 403
    client.cookies.clear()
    assert client.get(HEALTH).status_code == 401


@pytest.mark.parametrize("flag,expected", [(None, True), (True, True), (False, False), (0, True)])
def test_retention_safely_distinguishes_legacy_nas_and_migrated_window(host, flag, expected):
    record = {"status": "success", "at": NOW.isoformat(), "nas_enabled": True}
    if flag is not None:
        record["upgrade_review"] = flag
    (host / "retention.json").write_text(json.dumps(record))
    assert backup_health.check()["retention"]["upgrade_review"] is expected


def test_lost_timer_stuck_queue_clock_and_corrupt_retention(host):
    pulse = host / "heartbeat.json"
    pulse.unlink()
    with transaction() as db:
        job(db, "full", NOW - dt.timedelta(minutes=50))
        pending = job(db, "sync", NOW - dt.timedelta(minutes=11), "queued")
        target = backup_jobs.current(db)
        assert backup_health.summary(db, target, NOW)["alerts"] == ["queue_stalled", "timer_stale"]
        pending.state, pending.started_at = "running", NOW - dt.timedelta(minutes=8)
        assert backup_health.summary(db, target, NOW)["alerts"] == []
        assert "job_stalled" in backup_health.summary(db, target, NOW + dt.timedelta(minutes=23))["alerts"]
        pending.state, pending.finished_at = "failed", NOW
    pulse.write_text(json.dumps({"at": (NOW + dt.timedelta(minutes=4)).isoformat()}))
    file = host / "retention.json"
    file.write_bytes(b"unreadable")
    assert backup_health.check()["alerts"] == ["clock_skew", "retention_failed", "sync_failed"]
    file.write_text(json.dumps({"at": NOW.isoformat(), "status": "failed"}))
    pulse.write_bytes(b"{}")
    assert backup_health.check()["alerts"] == ["retention_failed", "sync_failed", "timer_stale"]


def test_public_probe_is_bounded_and_alert_transitions_are_redacted(host, client, monkeypatch, caplog):
    sent = []
    monkeypatch.setattr(error_reporting, "_send", lambda *args, **kw: sent.append((args, kw)))
    monkeypatch.setattr(backup_health, "_last_check", None)
    assert client.get("/healthz/backup").status_code == 503
    error_reporting.backup_alert("synthetic-private")
    assert not sent
    with caplog.at_level(logging.INFO, logger=backup_health.LOG.name):
        alerts = backup_health.observe(set())
        assert len(sent) == 2
        assert backup_health.observe(alerts) == alerts and len(sent) == 2
        assert client.get("/healthz").status_code == client.get("/readyz").status_code == 200
        response = client.get("/healthz/backup")
        assert response.status_code == 503 and response.json() == {"status": "unavailable"}
        assert response.headers["cache-control"] == "no-store"
        with transaction() as db:
            job(db, "full", NOW)
        assert not backup_health.observe(alerts)
        assert client.get("/healthz/backup").json() == {"status": "ok"}
        assert "backup_recovered" in caplog.text
        monkeypatch.setattr(backup_health, "_last_check", (backup_health.time.monotonic() - 151, True))
        assert client.get("/healthz/backup").status_code == 503

        def unavailable():
            raise RuntimeError("synthetic-private")

        monkeypatch.setattr(backup_health, "check", unavailable)
        assert backup_health.observe(set()) == {"monitor_unavailable"}
        assert "synthetic-private" not in caplog.text + str(sent)
        assert sent[-1][1]["operation"] == "monitor_unavailable"


def test_missed_daily_slot_catches_up_once_then_respects_interrupted_attempt(host, monkeypatch):
    with transaction() as db:
        job(db, "full", NOW - dt.timedelta(days=29))
        job(db, "database", NOW - dt.timedelta(minutes=1))
    claimed = backup_jobs.claim(scheduled=True)
    assert claimed["kind"] == "full"
    assert backup_jobs.claim(scheduled=True, initial_full=True) is None
    with transaction() as db:
        assert db.get(BackupJob, claimed["id"]).state == "interrupted"
    monkeypatch.setattr(backup_jobs, "now", lambda: NOW + dt.timedelta(hours=1))
    later = backup_jobs.claim(scheduled=True, initial_full=True)
    assert later["kind"] == "database"
    backup_jobs.finish(later["id"], {"job_id": later["id"], "status": "success"})
    monkeypatch.setattr(backup_jobs, "now", lambda: NOW.replace(hour=19))
    assert backup_jobs.claim(scheduled=True)["kind"] == "full"


def test_successful_inventory_only_for_current_idle_nas(host, monkeypatch):
    monkeypatch.setattr(settings(), "nas_backup_configured", True)
    key = "20261103T063000Z-12345678"
    with transaction() as db:
        job(db, "full", NOW, result={"checkpoint_id": key, "bytes": 300})
        job(db, "database", NOW, "failed")
    assert backup_runner.inventory()["jobs"] == {f"full-{key}.kcb": 300}
    with transaction() as db:
        row = job(db, "database", NOW, "running")
    with pytest.raises(Problem):
        backup_runner.inventory()
    with transaction() as db:
        db.get(BackupJob, row.id).state = "failed"
        db.get(BackupDestination, "checkpoints").version += 1
    assert backup_runner.inventory()["jobs"] == {}
    monkeypatch.setattr(settings(), "environment", "restore")
    with pytest.raises(Problem):
        backup_runner.inventory()


def test_rotation_marker_fences_admin_changes_until_finished_or_expired(host, client):
    state = client.get("/api/v1/storage").json()["backup"]["current"]
    body = {"kind": "full", "expected_version": state["version"], "confirmed": True}
    file = host / "retention.json"
    file.write_text(json.dumps({"status": "running", "at": NOW.isoformat()}))
    assert backup_health.check()["retention_running"] is True
    assert "retention_failed" not in backup_health.check()["alerts"]
    for method, endpoint, payload in [
        ("POST", "jobs", body),
        ("PUT", "", {"mode": "local", "confirmed": True, "expected_version": state["version"]}),
    ]:
        result = client.request(
            method,
            "/api/v1/storage/backup" + ("/" + endpoint if endpoint else ""),
            json=payload,
            headers={"Idempotency-Key": "synthetic-rotation-" + method},
        )
        assert result.status_code == 409 and result.json()["error"]["code"] == "backup_busy"
    file.write_text(json.dumps({"status": "running", "at": (NOW - dt.timedelta(minutes=31)).isoformat()}))
    assert "retention_failed" in backup_health.check()["alerts"]
    assert not backup_health.rotating()
    assert (
        client.post(
            "/api/v1/storage/backup/jobs",
            json=body,
            headers={"Idempotency-Key": "synthetic-rotation-finished"},
        ).status_code
        == 200
    )


def test_first_install_grace_never_masks_existing_stale_heartbeat(host, monkeypatch):
    monkeypatch.setattr(backup_health, "_started", backup_health.time.monotonic())
    pulse = host / "heartbeat.json"
    pulse.unlink()
    assert "timer_stale" not in backup_health.check()["alerts"]
    pulse.write_text(json.dumps({"at": (NOW - dt.timedelta(days=4)).isoformat()}))
    assert "timer_stale" in backup_health.check()["alerts"]
    pulse.unlink()
    monkeypatch.setattr(backup_health, "_started", backup_health.time.monotonic() - 91)
    assert "timer_stale" in backup_health.check()["alerts"]


@pytest.mark.parametrize(
    "state, minutes,failed",
    [
        ("failed", 0, True),
        ("running", 30, False),
        ("running", 31, True),
        ("running", -1, True),
        ("success", 120, False),
        ("success", 121, True),
        ("review", 0, False),
        ("bogus", 0, True),
    ],
)
def test_rollback_health_redaction_staleness_and_fence(host, client, monkeypatch, state, minutes, failed):
    with transaction() as db:
        job(db, "full", NOW)
    at = NOW - dt.timedelta(minutes=minutes)
    record = dict(
        at=at.isoformat(), status=state, upgrades=3, archives_removed=2, tags_removed=4, secret="synthetic-id"
    )
    file = host / "rollback-retention.json"
    file.write_text(json.dumps(record))
    response = client.get(HEALTH)
    assert response.status_code == 200 and "synthetic-id" not in response.text
    result = response.json()
    assert result["alerts"] == (["rollback_failed"] if failed else [])
    assert backup_health.rotating() == result["retention_running"] == (state == "running" and not failed)
    if not failed:
        assert result["rollback"]["status"] == state
    else:
        sent = []
        monkeypatch.setattr(error_reporting, "_send", lambda *a, **kw: sent.append(kw["operation"]))
        assert backup_health.observe(set()) == {"rollback_failed"}
        assert sent == ["rollback_failed"] and client.get("/healthz/backup").status_code == 503
    file.write_text("not a valid summary")
    assert backup_health.check()["alerts"] == ["rollback_failed"]
    file.unlink()
    (host / "retention.json").write_text(
        json.dumps(dict(status="success", at=NOW.isoformat(), rollback_required=True))
    )
    assert backup_health.check()["alerts"] == ["rollback_failed"]


@pytest.mark.parametrize(
    "state, minutes, alerts",
    [
        ("running", 30, []),
        ("running", 31, ["special_failed"]),
        ("running", -1, ["special_failed"]),
        ("success", 120, []),
        ("success", 121, ["special_failed"]),
        ("review", 0, []),
        ("review", 123, ["special_failed"]),
        ("failed", 0, ["special_failed"]),
        ("awaiting", 0, ["special_acceptance_required"]),
        ("invalid", 0, ["special_failed"]),
    ],
)
def test_special_health_fence_staleness_and_one_shot_alerts(
    host, client, monkeypatch, state, minutes, alerts
):
    with transaction() as db:
        job(db, "full", NOW)
    summary = dict(
        status="success" if state in ("awaiting", "invalid") else state,
        at=(NOW - dt.timedelta(minutes=minutes)).isoformat(),
        models=2 if state == "invalid" else 1,
        migrations=0,
        model_tags=2,
        migration_tags=0,
        observing=0,
        approved=0,
        awaiting=int(state == "awaiting"),
        digest="private-rollback-id",
        tree="private-folder",
    )
    path = host / "special-retention.json"
    path.write_text(json.dumps(summary))
    response = client.get(HEALTH)
    assert response.status_code == 200 and "private-" not in response.text
    data = response.json()
    assert data["alerts"] == alerts
    assert data["retention_running"] == backup_health.rotating() == (state == "running" and not alerts)
    sent = []
    monkeypatch.setattr(error_reporting, "_send", lambda *a, **kw: sent.append(kw["operation"]))
    observed = backup_health.observe(set())
    assert backup_health.observe(observed) == set(alerts)
    assert sent == alerts
    public = client.get("/healthz/backup")
    assert (
        public.status_code == (503 if alerts else 200)
        and "special" not in public.text
        and "private-" not in public.text
    )
    path.write_text("not a report")
    assert backup_health.check()["alerts"] == ["special_failed"]
    path.unlink()
    (host / "retention.json").write_text(
        json.dumps(dict(status="success", at=NOW.isoformat(), special_required=True))
    )
    assert backup_health.check()["alerts"] == ["special_failed"]


@pytest.mark.parametrize("section", ["embedding", "storage"])
def test_special_rotation_fences_new_migrations(host, client, section):
    (host / "special-retention.json").write_text(json.dumps({"status": "running", "at": NOW.isoformat()}))
    result = client.post(
        f"/api/v1/{section}/migrations",
        json={"target_id": None, "expected_version": 1, "confirmed": True},
        headers={"Idempotency-Key": "synthetic-" + section},
    )
    assert result.status_code == 409 and result.json()["error"]["code"] == "backup_busy"


def test_special_facts_daily_evidence_not_sync_or_inactive_target(host, monkeypatch):
    from knowledgecenter.models import StorageBinding

    with transaction() as db:
        if not db.get(StorageBinding, "originals"):
            db.add(StorageBinding(scope="originals", namespace="", version=1))
        job(db, "sync", NOW - dt.timedelta(days=6))
        job(db, "database", NOW - dt.timedelta(days=5), state="failed")
        job(db, "database", NOW - dt.timedelta(days=4), state="interrupted")
        job(db, "database", NOW - dt.timedelta(days=3))
        job(db, "database", NOW - dt.timedelta(days=3, minutes=5))
        job(db, "full", NOW, result={"checkpoint_id": "20261103T063000Z-0123abcd"})
    facts = backup_runner.special_facts()
    assert facts["major"] == 18 and facts["schema"] == "0029" and facts["original_root"]
    assert len(facts["days"]) == 2 and facts["full"] == "full-20261103T063000Z-0123abcd.kcb"
    with transaction() as db:
        for i in range(7, 47):
            job(db, "database", NOW - dt.timedelta(days=i))
    assert len(backup_runner.special_facts()["days"]) == 30
    with transaction() as db:
        backup_jobs.current(db).version += 1
    with pytest.raises(Problem, match="完整备份"):
        backup_runner.special_facts()
    with transaction() as db:
        job(db, "sync", NOW, "queued")
    with pytest.raises(Problem):
        backup_runner.special_facts()
    monkeypatch.setattr(settings(), "environment", "restore")
    with pytest.raises(Problem) as bad:
        backup_runner.special_facts()
    assert bad.value.code == "restore_fenced"


def test_rollback_target_verifies_current_object_copies_and_fences_recovery(host, monkeypatch):
    name = "full-20261103T063000Z-12345678.kcb"
    (host / name).write_bytes(b"test-backup")
    with transaction() as db:
        job(db, "full", NOW)
    with pytest.raises(Problem):
        backup_runner.rollback_target("../" + name)
    monkeypatch.setattr(
        backup_jobs, "snapshot", lambda row: {"mode": "object", "namespace": "test", "connection_id": "test"}
    )
    monkeypatch.setattr(backup_runner, "connection_store", lambda *_: object())
    monkeypatch.setattr(backup_runner, "remote_digest", lambda *a, **k: None)
    with pytest.raises(Problem):
        backup_runner.rollback_target(name)
    monkeypatch.setattr(
        backup_runner,
        "remote_digest",
        lambda _, n, limit: {"bytes": limit, "sha256": backup_runner.digest(host / n)},
    )
    assert backup_runner.rollback_target(name)["destination"]["mode"] == "object"
    with transaction() as db:
        job(db, "database", NOW, "queued")
    with pytest.raises(Problem):
        backup_runner.rollback_target(name)
    monkeypatch.setattr(settings(), "environment", "restore")
    with pytest.raises(Problem):
        backup_runner.rollback_target(name)
