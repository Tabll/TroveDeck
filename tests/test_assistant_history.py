from concurrent.futures import ThreadPoolExecutor
from threading import Event, get_ident
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select, text

from knowledgecenter import assistant_history as history
from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.assistant_api import RunInput
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import engine, transaction
from knowledgecenter.models import (
    AssistantConversation,
    AssistantEvent,
    AssistantImage,
    AssistantRun,
    AssistantToolCall,
    AssistantUsage,
    Audit,
    TodoList,
    now,
)


def conversation(client, title="Synthetic history", archived=False):
    result = client.post("/api/v1/assistant/conversations", json={"id": str(uuid4()), "title": title})
    assert result.status_code == 200
    row = result.json()
    if archived:
        with transaction() as db:
            db.get(AssistantConversation, row["id"]).archived = True
        row["archived"] = True
    return row


def payload(operation, rows, **kwargs):
    return {
        "operation": operation,
        "items": [{"id": row["id"], "expected_version": row["version"]} for row in rows],
        "confirm_delete": operation == "delete",
        **kwargs,
    }


def batch(client, operation, rows, key=None, **kwargs):
    return client.post(
        "/api/v1/assistant/conversations/batch",
        json=payload(operation, rows, **kwargs),
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def seed_run(owner, conv, *, state="completed", rich=False):
    request = RunInput(
        conversation_id=conv["id"], connection_id=str(uuid4()), prompt="Private synthetic prompt"
    )
    with transaction() as db:
        run = AssistantRun(
            owner_id=owner,
            conversation_id=conv["id"],
            request_key=str(uuid4()),
            request_hash=runtime.fingerprint(request.model_dump(mode="json")),
            prompt=request.prompt,
            connection_id=request.connection_id,
            connection_version=1,
            model={"name": "Synthetic", "model": "test", "protocol": "responses"},
            modules=[],
            session_hash="synthetic-session",
            state=state,
            context=[{"role": "user", "content": request.prompt}],
            blocks=[{"kind": "text", "key": "1:text", "text": "Private synthetic reply"}],
            event_seq=1,
            finished_at=now() if state in runtime.TERMINAL else None,
        )
        db.add(run)
        db.flush()
        result = {"run_id": run.id, "key": run.request_key, "request": request}
        if rich:
            image_id, call_id = str(uuid4()), str(uuid4())
            db.add(
                AssistantImage(
                    id=image_id,
                    owner_id=owner,
                    run_id=run.id,
                    name="private.png",
                    mime="image/png",
                    width=1,
                    height=1,
                    size=9,
                    source_hash="f" * 64,
                    content=b"synthetic",
                )
            )
            run.images = [{"id": image_id, "name": "private.png"}]
            db.add(
                AssistantEvent(
                    run_id=run.id, seq=1, kind="delta", payload={"delta": "Private synthetic reply"}
                )
            )
            db.add(
                AssistantToolCall(
                    id=call_id,
                    run_id=run.id,
                    ordinal=1,
                    provider_id="synthetic-call",
                    name="knowledge_read",
                    schema_hash="s" * 64,
                    arguments={"private": "synthetic tool arguments"},
                    fingerprint="f" * 64,
                    preview={"label": "Synthetic read"},
                    state="completed",
                    result={"private": "synthetic result"},
                )
            )
            db.add(
                AssistantUsage(
                    run_id=run.id,
                    owner_id=owner,
                    connection_id=request.connection_id,
                    model="test",
                    protocol="responses",
                    round=1,
                    input_tokens=120,
                    output_tokens=80,
                    total_tokens=200,
                    complete=True,
                    raw_usage={"input_tokens": 120, "output_tokens": 80},
                )
            )
            result.update(image_id=image_id, call_id=call_id)
        return result


def test_archive_restore_batches_are_versioned_idempotent_and_reject_stale_rows(client, user):
    rows = [conversation(client, title=f"Synthetic {i}") for i in range(2)]
    key = str(uuid4())
    first = batch(client, "archive", rows, key)
    assert first.status_code == 200, first.text
    assert first.json()["count"] == 2
    assert batch(client, "archive", rows, key).json() == first.json()
    assert batch(client, "restore", rows, key).status_code == 409
    archived = client.get("/api/v1/assistant/conversations?archived=true").json()["items"]
    assert len(archived) == 2 and all(row["version"] == 2 for row in archived)
    assert client.get("/api/v1/assistant/conversations").json()["items"] == []
    stale = [archived[0], {**archived[1], "version": 1}]
    assert batch(client, "restore", stale).status_code == 409
    assert len(client.get("/api/v1/assistant/conversations?archived=true").json()["items"]) == 2
    assert batch(client, "restore", archived).status_code == 200
    assert len(client.get("/api/v1/assistant/conversations").json()["items"]) == 2


@pytest.mark.parametrize("state", ["queued", "running", "awaiting_approval"])
def test_active_conversation_rejects_the_entire_archive_and_delete_batch(client, user, state):
    rows = [conversation(client) for _ in range(2)]
    seed_run(user, rows[1], state=state)
    assert batch(client, "archive", rows).json()["error"]["code"] == "assistant_busy"
    with transaction() as db:
        assert all(not db.get(AssistantConversation, row["id"]).archived for row in rows)
        for row in rows:
            db.get(AssistantConversation, row["id"]).archived = True
    assert batch(client, "delete", rows).json()["error"]["code"] == "assistant_busy"
    with transaction() as db:
        assert all(db.get(AssistantConversation, row["id"]).deleted_at is None for row in rows)


def test_delete_requires_archive_confirmation_csrf_and_a_bounded_unique_batch(client, user):
    normal, archived = conversation(client), conversation(client, archived=True)
    assert batch(client, "delete", [archived, normal]).status_code == 409
    assert batch(client, "delete", [archived], confirm_delete=False).status_code == 422
    assert batch(client, "archive", [normal, normal]).status_code == 422
    assert batch(client, "archive", []).status_code == 422
    too_many = [{"id": str(uuid4()), "version": 1} for _ in range(101)]
    assert batch(client, "archive", too_many).status_code == 422
    assert (
        client.post("/api/v1/assistant/conversations/batch", json=payload("archive", [normal])).status_code
        == 422
    )
    csrf = client.headers.pop("X-CSRF-Token")
    assert batch(client, "archive", [normal]).status_code == 403
    client.headers["X-CSRF-Token"] = csrf
    with transaction() as db:
        assert db.get(AssistantConversation, archived["id"]).deleted_at is None
        assert db.get(AssistantConversation, normal["id"]).archived is False


def test_foreign_or_missing_targets_roll_back_all_items_even_for_an_admin(client, user):
    from knowledgecenter.cli import create_user

    mine = conversation(client)
    foreign_owner = create_user("history-other", "synthetic-history-password")
    with transaction() as db:
        foreign = AssistantConversation(owner_id=foreign_owner, title="Another user's private title")
        db.add(foreign)
        db.flush()
        foreign_id = foreign.id
    assert batch(client, "archive", [mine, {"id": foreign_id, "version": 1}]).status_code == 404
    assert batch(client, "archive", [mine, {"id": str(uuid4()), "version": 1}]).status_code == 404
    with transaction() as db:
        assert db.get(AssistantConversation, mine["id"]).archived is False
        assert db.get(AssistantConversation, foreign_id).archived is False


def test_delete_clears_private_content_fences_all_old_urls_and_keeps_usage(client, user):
    rows = [conversation(client, archived=True) for _ in range(2)]
    runs = [seed_run(user, row, rich=True) for row in rows]
    before = client.get("/api/v1/assistant/usage").json()
    with transaction() as db:
        todo_count = db.scalar(select(func.count()).select_from(TodoList))
    key = str(uuid4())
    result = batch(client, "delete", rows, key)
    assert result.status_code == 200, result.text
    assert result.json()["count"] == 2
    assert batch(client, "delete", rows, key).json() == result.json()
    assert batch(client, "delete", rows).status_code == 404
    assert client.get("/api/v1/assistant/conversations?archived=true").json()["items"] == []
    assert client.get("/api/v1/assistant/usage").json() == before
    for row, run in zip(rows, runs, strict=True):
        for path in (
            "conversations/" + row["id"],
            "runs/" + run["run_id"],
            "runs/" + run["run_id"] + "/events",
            "images/" + run["image_id"],
        ):
            assert client.get("/api/v1/assistant/" + path).status_code == 404
        assert client.post("/api/v1/assistant/conversations", json={"id": row["id"]}).status_code == 404
        assert (
            client.put(
                "/api/v1/assistant/conversations/" + row["id"],
                json={"title": "Restore?", "archived": False, "expected_version": 2},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/assistant/approvals/" + run["call_id"], json={"allow": True, "fingerprint": "f" * 64}
            ).status_code
            == 404
        )
        # An old uncertain send retry must not recreate a purged answer.
        with pytest.raises(Problem) as failure:
            runtime.start_run(Actor(user, "user:" + user), "synthetic-session", run["request"], run["key"])
        assert failure.value.status == 404
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(TodoList)) == todo_count
        assert (
            db.scalar(
                select(func.count()).select_from(Audit).where(Audit.action == "assistant.conversation_delete")
            )
            == 2
        )
        for model in (AssistantImage, AssistantEvent, AssistantToolCall):
            assert db.scalar(select(func.count()).select_from(model)) == 0
        for item in db.scalars(select(AssistantRun)):
            assert item.prompt == "" and item.context == [] and item.blocks == [] and item.images == []
            assert (
                item.error is None
                and item.request_hash == ""
                and item.session_hash == ""
                and item.cancel_requested
            )
        assert all(
            row.title == "已删除对话" and row.deleted_at is not None
            for row in db.scalars(select(AssistantConversation))
        )


def test_late_usage_after_deletion_preserves_accounting_without_recreating_events(client, user):
    row = conversation(client, archived=True)
    seed_run(user, row, rich=True)
    assert batch(client, "delete", [row]).status_code == 200
    with transaction() as db:
        usage_id = db.scalar(select(AssistantUsage.id))
    accumulator = providers.ResponseAccumulator("responses", "synthetic-connection")
    accumulator.raw_usage = {"input_tokens": 120, "output_tokens": 90}
    runtime.save_usage(usage_id, accumulator, True)
    with transaction() as db:
        assert db.get(AssistantUsage, usage_id).total_tokens == 210
        assert db.scalar(select(func.count()).select_from(AssistantEvent)) == 0
        assert db.scalar(select(AssistantRun.prompt)) == ""


def test_concurrent_batches_cannot_archive_a_newer_version_twice(client, user):
    row = conversation(client)
    data = history.ConversationBatch(**payload("archive", [row]))

    def change():
        try:
            history.change_conversations(Actor(user, "user:" + user), data, str(uuid4()))
            return 200
        except Problem as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: change(), range(2))) == [200, 409]
    with transaction() as db:
        assert db.get(AssistantConversation, row["id"]).version == 2


def test_deletion_waits_for_inflight_usage_and_clears_its_final_event(client, user):
    row = conversation(client, archived=True)
    run = seed_run(user, row, rich=True)
    reaching_run_lock = Event()
    deletion_thread = []

    def observe_run_lock(conn, cursor, statement, parameters, context, executemany):
        if deletion_thread and get_ident() == deletion_thread[0] and "assistant_runs" in statement:
            if "FOR UPDATE" in statement or statement.startswith("UPDATE assistant_runs"):
                reaching_run_lock.set()

    def remove():
        deletion_thread.append(get_ident())
        return history.change_conversations(
            Actor(user, "user:" + user), history.ConversationBatch(**payload("delete", [row])), str(uuid4())
        )

    event.listen(engine(), "before_cursor_execute", observe_run_lock)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction() as db:
                current = db.get(AssistantRun, run["run_id"], with_for_update=True)
                future = pool.submit(remove)
                assert reaching_run_lock.wait(5), "Deletion did not reach the in-flight run"
                usage = db.scalar(select(AssistantUsage).where(AssistantUsage.run_id == current.id))
                usage.output_tokens, usage.total_tokens = 90, 210
                runtime.emit(db, current, "usage", runtime.public_usage(usage))
            assert future.result(timeout=5)["count"] == 1
    finally:
        event.remove(engine(), "before_cursor_execute", observe_run_lock)
    with transaction() as db:
        assert db.scalar(select(AssistantUsage.total_tokens)) == 210
        assert db.scalar(select(func.count()).select_from(AssistantEvent)) == 0


def test_a_new_message_invalidates_the_history_selection_and_blocks_archival(client, user, monkeypatch):
    row = conversation(client)
    monkeypatch.setattr(
        runtime.catalog,
        "get_connection",
        lambda *args, **kwargs: {
            "id": str(uuid4()),
            "version": 1,
            "kind": "model",
            "name": "Synthetic",
            "protocol": "responses",
            "config": {
                "model": "synthetic",
                "default_reasoning": "default",
                "reasoning_options": ["default"],
            },
        },
    )
    request = RunInput(
        conversation_id=row["id"], connection_id=str(uuid4()), prompt="A new message", modules=[]
    )
    run = runtime.start_run(Actor(user, "user:" + user), "synthetic-session", request, str(uuid4()))
    assert batch(client, "archive", [row]).json()["error"]["code"] == "version_conflict"
    fresh = client.get("/api/v1/assistant/conversations/" + row["id"]).json()
    assert fresh["version"] == row["version"] + 1
    assert batch(client, "archive", [fresh]).json()["error"]["code"] == "assistant_busy"
    runtime.finish_run(run["id"], "canceled")
    assert batch(client, "archive", [fresh]).status_code == 200


def test_deletion_migration_allows_empty_downgrade_but_fences_nonempty_deletions(client, user):
    from alembic import command
    from alembic.config import Config

    command.downgrade(Config("alembic.ini"), "0012")
    command.upgrade(Config("alembic.ini"), "head")
    row = conversation(client, archived=True)
    assert batch(client, "delete", [row]).status_code == 200
    with transaction() as db:
        before_revision = db.scalar(text("SELECT version_num FROM alembic_version"))
    with pytest.raises(RuntimeError, match="reviewed retirement"):
        command.downgrade(Config("alembic.ini"), "0012")
    with transaction() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == before_revision
        assert db.get(AssistantConversation, row["id"]).deleted_at is not None
