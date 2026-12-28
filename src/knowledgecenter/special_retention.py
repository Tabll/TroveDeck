"""Rotate dedicated model and migration rollback materials, always under backup.lock."""

import datetime as dt
import json
import os
from dataclasses import dataclass

from . import backup_retention as backups
from . import rollback_retention as apps
from . import special_files as files
from . import special_migrations as migrations
from . import special_runtime as live

STATE = "private/special-retention.json"
ENROLLED = "private/special-retention.enabled"
REPORT = "backups/special-retention.json"


def enabled(root):
    return (
        os.path.lexists(root / STATE)
        or os.path.lexists(root / ENROLLED)
        or any((root / "private").glob(".retiring-*"))
        or os.path.lexists(root / REPORT)
        or any((root / "reports").glob("*model*update*.json"))
        or any(
            os.path.lexists(root / "reports" / name) or any((root / "private").glob(prefix + "*"))
            for name, prefix, _, _ in migrations.RULES.values()
        )
    )


def report(root, status, **summary):
    backups.write_json(
        root / REPORT, dict(status=status, at=dt.datetime.now(dt.UTC).isoformat(), **summary), 0o644
    )


def _state(root):
    if not os.path.lexists(root / STATE):
        if os.path.lexists(root / ENROLLED):
            raise ValueError("missing_special_catalog")
        return None
    state = files.record(root / STATE, private=True)
    if state.pop("checksum") != backups._hash(state):
        raise ValueError("corrupt_special_state")
    if (
        state["version"] != 1
        or set(state) != {"version", "model", "retired", "approval", "retiring"}
        or not isinstance(state["retired"], dict)
        or state["retired"].keys() - migrations.RULES.keys()
    ):
        raise ValueError("invalid_special_state")
    return state


def _commit(root, state):
    sealed = dict(state, checksum=backups._hash(state))
    if len(json.dumps(sealed, sort_keys=True).encode()) > files.MAX_RECORD:
        raise ValueError("oversized_special_state")
    backups.write_json(root / STATE, sealed)
    if not os.path.lexists(root / ENROLLED):
        backups.write_json(root / ENROLLED, {"version": 1})
    with backups._directory(root / "private") as fd:
        os.fsync(fd)


def record_model(host, tag):
    """Publish a single successful switch. Rotation separately probes the fallback before any removal."""
    root = host.ROOT
    try:
        match = live.MODEL_TAG.fullmatch(tag)
        folder = root / "reports"
        if not match or folder.resolve() != folder or folder.stat().st_mode & 0o022:
            raise ValueError("invalid_model_registration")
        state = _state(root)
        if state and state["retiring"] is not None:
            raise ValueError("special_retirement_pending")
        now = _now()
        _backup_fence(root, now)
        runtime = live.observe(host.COMPOSE)
        record = dict(
            status="success",
            rollback_tag=tag,
            previous_image=runtime.images.tags[tag],
            current_image=runtime.images.tags[live.MODEL],
            updated_at=now.isoformat(),
        )
        model, _ = live.model_plan(root, runtime, state and state["model"], now, candidate=record)
        if model["tag"] != tag or live.observe(host.COMPOSE).identity() != runtime.identity():
            raise ValueError("model_registration_changed")
        path = folder / ("model-update-" + match[1] + ".json")
        with path.open("x") as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(record, output, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        with backups._directory(folder) as fd:
            os.fsync(fd)
    except Exception:
        report(root, "failed")
        raise
    return {"recorded": True}


def _paths(root, events):
    sources = {}
    stages = {}
    for kind, ev in events.items():
        entries = files.paths(root, kind, ev["stamp"])
        sources.update(entries)
        stages.update({name: files.staging(root, name, ev["stamp"]) for name in entries})
    return sources, stages


def _inventory(root, runtime, events, journal):
    sources, stages = _paths(root, events)
    files.guard(root, [*sources.values(), *stages.values()], runtime.mounts)
    if set((root / "private").glob(".retiring-*")) - set(stages.values()):
        raise ValueError("unexpected_retirement_stage")
    current = {}
    for slot, path in sources.items():
        stage = stages[slot]
        if os.path.lexists(stage):
            if not journal or os.path.lexists(path):
                raise ValueError("unexpected_retirement_stage")
            path = stage
        if not journal or os.path.lexists(path):
            tree = files.snapshot(path)
            if journal:
                expected = journal["trees"][slot]
                if any(expected.get(k) != v for k, v in tree.items()) or (path != stage and tree != expected):
                    raise ValueError("interrupted_material_changed")
            current[slot] = tree
    return current


def _binding(config, facts):
    return backups._hash(
        [
            config,
            facts["source_version"],
            facts["destination"],
            facts["version"],
            facts["major"],
            facts["schema"],
        ]
    )


def _backup_fence(root, now):
    apps_state = apps._state(root)
    if apps_state and apps_state["retiring"] is not None:
        raise ValueError("application_retirement_pending")
    _, pending = backups._receipts(root / "private", now)
    if pending:
        raise ValueError("installation_pending")
    return backups._hash([apps_state, backups.read_catalog(root / "private/backup-retention.json")])


@dataclass
class Plan:
    fingerprint: str
    prior: dict | None
    next_state: dict
    events: dict
    trees: dict
    tags: dict
    summary: dict
    runtime: live.Runtime
    facts: dict
    config: dict
    evidence: dict | None
    fence: str


def prepare(host, now, *, receipt=None, resume=False, defer=False):
    root = host.ROOT
    if (
        root.resolve() != root
        or (root / "reports").is_symlink()
        or (root / "private").is_symlink()
        or (root / "private").stat().st_mode & 0o077
    ):
        raise ValueError("unsafe_special_root")
    prior = _state(root)
    retired = prior["retired"] if prior else {}
    journal = prior and prior["retiring"]
    if (
        (not journal and any((root / "private").glob(".retiring-*")))
        or resume != (journal is not None)
        or (resume and defer)
    ):
        raise ValueError("review_interrupted_special_retirement")
    fence = _backup_fence(root, now)
    runtime = live.observe(host.COMPOSE)
    if journal:
        # A previous batch may have lost the Docker reply. Accept only its exact remaining aliases.
        model = prior["model"]
        drop = {k: v for k, v in journal["tags"].items() if k in runtime.images.tags}
        if (
            backups._hash({k: v for k, v in runtime.images.tags.items() if k not in drop})
            != journal["survivors"]
        ):
            raise ValueError("unexpected_surviving_images")
        if model and (
            runtime.images.tags.get(model["tag"]) != model["previous"]
            or runtime.images.tags[live.MODEL] != model["current"]
            or model["weights"] != runtime.weights()
        ):
            raise ValueError("protected_model_changed")
    else:
        model, drop = live.model_plan(root, runtime, prior and prior["model"], now, enrolling=prior is None)
    if defer and (not receipt or drop):
        raise ValueError("only_verified_migrations_may_be_staged")
    active = migrations.events(root, retired, now)
    if not journal:
        sources, stages = _paths(root, active)
        files.guard(root, [*sources.values(), *stages.values()], runtime.mounts)
        if any(not path.is_dir() for path in sources.values()):
            raise ValueError("missing_migration_material")
    config = host.storage_configuration()
    approval = prior and prior["approval"]
    facts = {}
    ready = {}
    trees = {}
    evidence = None
    waiting = 0
    if (
        active
        or drop
        or receipt is not None
        or journal
        or approval
        or (model and (not prior or prior["model"] != model))
    ):
        facts = host.runner("special-facts")
        live.verify_storage(root, config, runtime, active, facts)
        ready = {k: v for k, v in active.items() if migrations.qualified(v, facts, now)}
        if receipt is not None and not receipt:
            raise ValueError("empty_receipt")
        if receipt and not active:
            raise ValueError("no_open_migration")
        if journal:
            ready = journal["events"]
            if any(active.get(k) != v or not migrations.qualified(v, facts, now) for k, v in ready.items()):
                raise ValueError("interrupted_migration_changed")
            evidence = receipt or journal["evidence"]
        elif receipt:
            evidence = receipt
        elif approval and approval["full"] == facts["full"]:
            evidence = approval["evidence"]
        elif approval:
            approval = None
        if ready or evidence or drop or journal or model and (not prior or prior["model"] != model):
            migrations.verify_backup(root, host, config, facts, now, evidence)
        binding = _binding(config, facts)
        if journal and binding != journal["binding"]:
            raise ValueError("interrupted_binding_changed")
        if evidence:
            scope = ready
            if not journal and not receipt:
                scope = approval["events"]
                if any(ready.get(k) != v for k, v in scope.items()):
                    raise ValueError("approved_event_changed")
                waiting = len(ready) - len(scope)
                ready = scope
            if any(
                backups.timestamp(facts["full"]) <= dt.datetime.fromisoformat(ev["at"])
                for ev in scope.values()
            ):
                raise ValueError("post_migration_drill_required")
            if journal and not ready:
                raise ValueError("unexpected_resume_receipt")
            trees = _inventory(root, runtime, scope, journal)
            if not journal:
                for kind, event in scope.items():
                    migrations.inspect_group(root, kind, event, trees, config)
                tags = migrations.bound_tags(root, scope, runtime.images, model)
                seal = backups._hash([scope, trees, tags, binding])
                if not receipt and approval["seal"] != seal:
                    raise ValueError("approved_migration_changed")
                approval = (
                    dict(full=facts["full"], evidence=evidence, seal=seal, events=scope) if scope else None
                )
                drop.update(tags)
            elif "nas" in ready:
                migrations.check_remote(config, journal["trees"]["source"])
        elif journal and ready:
            raise ValueError("missing_restore_evidence")
    if not evidence:
        waiting = len(ready)
        ready = {}
    if defer and not ready:
        raise ValueError("no_mature_migration_to_defer")
    live.validate_tags(runtime, drop)
    if model and model["tag"] in drop:
        raise ValueError("protected_model_selected")
    state = dict(version=1, model=model, retired=retired, approval=approval, retiring=journal)
    counts = dict(
        models=int(bool(model)),
        model_tags=sum(bool(live.MODEL_TAG.fullmatch(t)) for t in drop),
        migration_tags=sum(bool(live.SPECIAL_TAG.fullmatch(t)) for t in drop),
        migrations=len(ready),
        directories=len(trees),
        bytes=sum(files.size(t) for t in trees.values()),
        awaiting=waiting,
        observing=len(active) - len(ready) - waiting,
        resume=resume,
    )
    fp = backups._hash(
        [prior, state, active, trees, drop, counts, runtime.identity(), facts, config, fence, defer, evidence]
    )
    return Plan(fp, prior, state, ready, trees, drop, counts, runtime, facts, config, evidence, fence)


def _apply(host, plan, now, defer):
    root = host.ROOT
    state = plan.next_state
    if _state(root) != plan.prior or _backup_fence(root, now) != plan.fence:
        raise ValueError("special_state_changed")
    if (not plan.events and not plan.tags and state["retiring"] is None) or defer:
        if state != plan.prior:
            _commit(root, state)
        return
    if not state["retiring"]:
        survivors = {k: v for k, v in plan.runtime.images.tags.items() if k not in plan.tags}
        state["retiring"] = dict(
            events=plan.events,
            trees=plan.trees,
            tags=plan.tags,
            evidence=plan.evidence,
            binding=_binding(plan.config, plan.facts),
            survivors=backups._hash(survivors),
        )
        _commit(root, state)
    journal = state["retiring"]
    sources, stages = _paths(root, plan.events)

    def guard():
        current = live.observe(host.COMPOSE)
        if current.identity() != plan.runtime.identity() or _state(root) != state:
            raise ValueError("special_runtime_changed")
        if host.storage_configuration() != plan.config or _backup_fence(root, now) != plan.fence:
            raise ValueError("retention_binding_changed")
        records = migrations.events(root, state["retired"], now)
        if any(records.get(k) != ev for k, ev in plan.events.items()):
            raise ValueError("retiring_event_changed")
        live.verify_storage(root, plan.config, current, plan.events, plan.facts)
        files.guard(root, [*sources.values(), *stages.values()], current.mounts)
        return current

    current = guard()
    if _inventory(root, current, plan.events, journal) != plan.trees:
        raise ValueError("approved_inventory_changed")
    for slot in plan.trees:
        if not os.path.lexists(stages[slot]):
            files.move(sources[slot], stages[slot], plan.trees[slot])
    # Inactive directories are now private. Recheck the entire batch before irreversible work.
    current = guard()
    if (
        any(os.path.lexists(p) for p in sources.values())
        or _inventory(root, current, plan.events, journal) != plan.trees
    ):
        raise ValueError("staged_inventory_changed")
    if host.runner("special-facts") != plan.facts:
        raise ValueError("special_facts_changed")
    migrations.verify_backup(root, host, plan.config, plan.facts, now, plan.evidence)
    if "nas" in plan.events:
        migrations.check_remote(plan.config, journal["trees"]["source"])
    live.remove_tags(plan.runtime, plan.tags)
    for slot, tree in plan.trees.items():
        guard()
        if "nas" in plan.events:
            migrations.check_remote(plan.config, journal["trees"]["source"])
        files.remove(stages[slot], tree)
    guard()
    if any(os.path.lexists(p) for p in [*sources.values(), *stages.values()]):
        raise ValueError("retired_material_reappeared")
    state["retired"] = dict(state["retired"])
    for kind, event in plan.events.items():
        state["retired"][kind] = dict(
            event=event, at=now.isoformat(), acceptance=backups._hash(plan.evidence)
        )
    if plan.events:
        state["approval"] = None
    state["retiring"] = None
    _commit(root, state)


def _now():
    return dt.datetime.now(dt.UTC)


def manage(host, *, expected=None, receipt=None, resume=False, defer=False, automatic=False):
    """Preview is read-only. Enrollment, staged approval and resumption require the reviewed fingerprint."""
    root = host.ROOT
    if automatic and (expected is not None or receipt or resume or defer):
        raise ValueError("manual_special_options")
    writing = automatic or expected is not None
    try:
        if automatic and not os.path.lexists(root / STATE):
            if os.path.lexists(root / ENROLLED) or any((root / "private").glob(".retiring-*")):
                raise ValueError("missing_special_catalog")
            if os.path.lexists(root / REPORT):
                if files.record(root / REPORT).get("status") != "review":
                    raise ValueError("missing_special_catalog")
                # Do not renew an unacknowledged first review. The health deadline must still fire.
                return
            report(root, "review")
            return
        if writing:
            report(root, "running")
        options = dict(receipt=receipt, resume=resume, defer=defer)
        now = _now()
        plan = prepare(host, now, **options)
        if writing:
            if not automatic and expected != plan.fingerprint:
                raise ValueError("special_preview_changed")
            previous = plan.prior and plan.prior["model"]
            if plan.next_state["model"] != previous:
                live.probe(plan.runtime, plan.next_state["model"])
            if plan.events or plan.tags or plan.prior != plan.next_state or resume:
                confirmed = prepare(host, _now(), **options)
                if confirmed.fingerprint != plan.fingerprint:
                    raise ValueError("special_review_changed")
                plan = confirmed
            _apply(host, plan, now, defer)
            counts = plan.summary.copy()
            if defer:
                counts.update(migrations=0, directories=0, bytes=0, migration_tags=0)
            counts["approved"] = len(plan.events) if defer else 0
            counts["resume"] = False
            report(root, "success", **counts)
        return dict(fingerprint=plan.fingerprint, applied=writing, deferred=defer, **plan.summary)
    except Exception:
        if writing:
            report(root, "failed")
        raise
