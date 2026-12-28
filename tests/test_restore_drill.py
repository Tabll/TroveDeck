"""A real PostgreSQL dump/restore, encrypted checkpoint and independent synthetic-vault recovery."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import create_engine, func, select, text

from knowledgecenter.actions import invoke
from knowledgecenter.backup_crypto import decrypt, encrypt
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.embedding import chunk_id
from knowledgecenter.knowledge import CHUNK_VERSION, PARSER_VERSION
from knowledgecenter.models import (
    AssistantConversation,
    AssistantImage,
    AssistantRun,
    AssistantToolCall,
    Book,
    CalendarSchedule,
    Chunk,
    Client,
    Library,
    Salary,
    Todo,
    TodoRun,
    User,
    WebSession,
)
from knowledgecenter.restore import fence_restored_work
from knowledgecenter.vault_ops import restore_machine


def seed_block_workspace(client, call, read, user, library, document):
    from test_document_blocks import base, blocks, make
    from test_document_paragraphs import suggestion

    first = blocks(read, document)[0]
    href = f"/app/knowledge?id={document['id']}&block={first['block_id']}&embed=1"
    source = make(call, library, '<p>{{topic}}</p><p><a href="' + href + '">Live</a></p>', search_enabled=False)
    template = call("kb_save_template", {**base(source), "name": "Recovery"}).json()
    key = {"template_id": template["id"], "template_version": 1, "values": {"topic": "Restore"}}
    draft = call("kb_use_template", {**key, "title": "Private restore draft"}).json()
    scopes = {scope: [library] for scope in ("kb:read", "kb:structure", "kb:propose")}
    client_id = client.post("/api/v1/clients", json={"name": "proposal-restore", "scopes": scopes}).json()["id"]
    with transaction() as db:
        pending = invoke(
            db,
            Actor(user, "client:" + client_id, kind="ai", scopes=scopes),
            "kb_propose_paragraphs",
            suggestion(document, [first], ["Do not reapply after recovery."]),
            str(uuid4()),
        )
    return first, source["id"], key, draft["id"], pending["artifact_id"], client_id


def verify_block_restore(db, user, saved):
    from knowledgecenter.models import AssistantArtifact, TemplateUse

    first, source, key, draft_id, artifact_id, client_id = saved
    person = Actor(user, "restore-block-check")
    result = invoke(db, person, "kb_read_blocks", {"document_id": first["document_id"]})
    assert result["items"] == [first]
    outgoing = invoke(db, person, "kb_document_links", {"document_id": source})["items"]
    assert len(outgoing) == 1 and outgoing[0]["embedded"]
    assert outgoing[0]["block_id"] == first["block_id"] and outgoing[0]["excerpt"] == first["text"]
    assert "Restore" in invoke(db, person, "kb_preview_template", key)["text"]
    assert db.get(TemplateUse, draft_id).properties == key["values"]
    draft = invoke(db, person, "article_read_draft", {"draft_id": draft_id, "account_id": user})
    assert draft["state"] == "active" and "Restore" in draft["body"]
    assert db.get(Client, client_id).revoked_at is not None
    pending = db.get(AssistantArtifact, artifact_id)
    assert pending.state == "expired" and pending.payload == {} and pending.byte_size == 0
    assert not invoke(db, person, "kb_paragraph_inbox", {})["items"]


@pytest.mark.parametrize("reading_only", [False, True])
def test_real_encrypted_database_restore_and_fencing(
    client, call, read, user, tmp_path, monkeypatch, database_container, reading_only
):
    if reading_only and os.environ.get("KC_EXPORT_RESTORE_FIXTURE") == "1":
        pytest.skip("The legacy manual export uses its searchable fixture only")
    tick = time.monotonic()
    call("appearance_update", {"theme_color":"#7656a6", "theme_mode":"system", "expected_version":1})
    list_id = read("todo_list_lists")["items"][0]["id"]
    item = call("todo_create_item", {"list_id": list_id, "title": "恢复演练", "assignee_type": "ai"}).json()
    access = client.post(
        "/api/v1/clients", json={"name": "synthetic-restore", "scopes": {"todo:execute": [list_id]}}
    ).json()
    actor = Actor(user, "client:" + access["id"], kind="ai", scopes={"todo:execute": [list_id]})
    with transaction() as db:
        run = invoke(
            db,
            actor,
            "todo_claim_item",
            {"item_id": item["id"], "expected_version": 1},
            "restore-drill-claim",
        )
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account",
        {"book_id": book, "name": "恢复账户", "opening_date": "2026-10-01", "opening_balance": "100.00"},
    ).json()["id"]
    call(
        "finance_create_entry",
        {
            "book_id": book,
            "account_id": account,
            "business_date": "2026-10-11",
            "currency": "CNY",
            "kind": "expense",
            "amount": "12.30",
        },
    )
    schedule = call(
        "calendar_save_schedule",
        {
            "definition": {
                "title": "恢复暂停验证",
                "start_at": (datetime.now(UTC) + timedelta(days=2))
                .replace(tzinfo=None, microsecond=0)
                .isoformat(),
                "repeat": "monthly",
                "action_kind": "entry",
                "entry": {"book_id": book, "account_id": account, "amount": "1.00"},
            }
        },
    ).json()
    salary_cash = call(
        "finance_create_account", {"book_id": book, "name": "恢复工资卡", "opening_date": "2026-01-01"}
    ).json()["id"]
    salary_fund = call(
        "finance_create_account",
        {
            "book_id": book,
            "name": "恢复公积金",
            "benefit_kind": "provident",
            "opening_date": "2026-01-01",
            "opening_balance": "10",
        },
    ).json()["id"]
    salary_config = {
        "book_id": book,
        "account_id": salary_cash,
        "base_salary": "100",
        "benefits": [
            {
                "kind": "provident",
                "employee_base": "100",
                "employer_base": "100",
                "employee_rate": "1",
                "employer_rate": "1",
                "employee_credit_rate": "100",
                "employer_credit_rate": "100",
                "credit_account_id": salary_fund,
            }
        ],
    }
    wage = call(
        "finance_save_salary",
        {"title": "恢复工资", "period": "2026-09", "pay_date": "2026-10-01", "config": salary_config},
    ).json()
    call(
        "finance_confirm_salary",
        {
            "salary_id": wage["id"],
            "expected_version": wage["version"],
            "title": wage["title"],
            "period": wage["period"],
            "pay_date": wage["pay_date"],
            "config": salary_config,
        },
    )
    salary_plan = call(
        "calendar_save_schedule",
        {
            "definition": {
                "title": "恢复工资预填",
                "start_at": (datetime.now(UTC) + timedelta(days=2))
                .replace(tzinfo=None, microsecond=0)
                .isoformat(),
                "repeat": "monthly",
                "action_kind": "salary",
                "salary": salary_config,
            }
        },
    ).json()
    from knowledgecenter.scheduling import run_due

    assert run_due(datetime.now(UTC)) == 1
    pending_salary = next(s for s in read("finance_list_salaries")["items"] if s["state"] == "pending")
    secret = call(
        "secrets_create", {"name": "恢复演练合成凭据", "password": "SYNTHETIC_ONLY_NO_ACCOUNT_20261012"}
    ).json()
    library = read("kb_list_libraries")["items"][0]["id"]
    original = b"Synthetic immutable original for restore drill."
    document = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": ("restore.txt", original)},
        headers={"Idempotency-Key": "restore-drill-upload"},
    ).json()
    working_copy = call("article_save_draft", {
        "draft_id": str(uuid4()), "account_id": user, "expected_version": 0,
        "library_id": library, "document_id": document["id"], "base_hash": document["content_hash"],
        "base_version": document["lifecycle_version"], "format": "text", "title": "Unpublished recovery draft",
        "body": "Synthetic working copy retained independently of the published original.",
    }).json()
    source_history = read("kb_list_source_versions", {"document_id": document["id"]})
    token = settings().worker_token_file
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text("synthetic-restore-worker")
    headers = {"Authorization": "Bearer synthetic-restore-worker"}
    with transaction() as db:
        library_row = db.get(Library, library)
        library_row.online = True
        directory = library_row.directory
    job = client.post("/internal/v1/jobs/claim", headers=headers, json={}).json()["job"]
    checksum = hashlib.sha256(original).hexdigest()
    revision = hashlib.sha256(
        (checksum + PARSER_VERSION + CHUNK_VERSION + settings().embedding_revision).encode()
    ).hexdigest()
    result = client.post(
        "/internal/v1/jobs/publish",
        headers=headers,
        json={
            "job_id": job["id"],
            "lease_token": job["lease_token"],
            "content_hash": checksum,
            "revision": revision,
            "model_revision": settings().embedding_revision,
            "chunks": [
                {
                    "id": chunk_id(document["id"], revision, 0),
                    "text": original.decode(),
                    "location": {"line_start": 1},
                }
            ],
        },
    )
    assert result.status_code == 200
    saved_blocks = None
    if os.environ.get("KC_EXPORT_RESTORE_FIXTURE") != "1":
        current = read("kb_list_documents")["items"][0]
        saved_blocks = seed_block_workspace(client, call, read, user, library, current)
    if reading_only:
        document = current
        call("kb_update_document", {"document_id": document["id"], "expected_version": document["lifecycle_version"], "expected_hash": document["content_hash"], "search_enabled": False, "favorite": True, "labels": ["restore-only"]})
    if os.environ.get("KC_EXPORT_RESTORE_FIXTURE") == "1":
        with transaction() as db:
            db.get(Book, book).name = "验收·合成数据 local-restore"
            db.get(Library, library).name = "验收·合成数据 local-restore"
    # Assistant credentials use the independent vault envelope, not the old machine key.
    from test_assistant_images import png

    from knowledgecenter import assistant_config, assistant_images, embedding_config
    from knowledgecenter.models import EmbeddingBinding, EmbeddingProfile

    embedding_model = embedding_config.save(
        Actor(user, "user:" + user, admin=True),
        embedding_config.ProfileInput(
            name="Restore embedding",
            protocol="openai",
            endpoint="https://synthetic.example/v1/embeddings",
            model="synthetic",
            dimensions=32,
            api_key="synthetic-restore-embedding-key",
        ),
        key="embedding-restore-config",
    )
    with transaction(vault=True) as db:
        db.get(EmbeddingProfile, embedding_model["id"]).tested_version = 1

    image_actor = Actor(user, "user:" + user, admin=True)
    web_connection = assistant_config.save_connection(image_actor, assistant_config.ConnectionInput(
        kind="web", name="Restore web", protocol="deepseek_tools", endpoint="https://synthetic.example",
        api_key="synthetic-restore-web-key", enabled=True), key="web-restore-config")
    speech_connection = assistant_config.save_connection(image_actor, assistant_config.ConnectionInput(
        kind="speech", name="Restore ASR", protocol="deepseek_asr", endpoint="https://synthetic.example",
        api_key="synthetic-restore-speech-key", enabled=True), key="speech-restore-config")
    image_item = assistant_images.save_image(image_actor, str(uuid4()), png(), "restore.png")
    with transaction() as db:
        image_content = db.get(AssistantImage, image_item["id"]).content

    assistant_model = assistant_config.save_connection(
        Actor(user, "user:" + user, admin=True),
        assistant_config.ConnectionInput(
            name="Restore model",
            kind="model",
            protocol="responses",
            endpoint="https://synthetic.example/v1",
            model="synthetic",
            api_key="synthetic-restore-provider-key",
            enabled=True,
        ),
        key="assistant-restore-config",
    )
    personal_mcp = assistant_config.save_connection(
        image_actor,
        assistant_config.ConnectionInput(name="Restore personal MCP", kind="mcp",
            protocol="streamable_http", endpoint="https://synthetic.example/mcp",
            api_key="synthetic-restore-private-mcp", enabled=True),
        key="assistant-restore-personal",
    )
    from knowledgecenter import assistant_operations, membership
    from knowledgecenter.models import MembershipPlan
    with transaction() as db:
        assistant_operations.policy(db).max_running = 3
        membership.defaults(db)
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "assistant_storage_bytes": 1234567}
    from knowledgecenter import assistant_memory
    from knowledgecenter.models import AssistantContext, AssistantMemory, AssistantMemorySettings
    remembered = assistant_memory.save(Actor(user, "user:" + user), assistant_memory.MemoryInput(content="合成恢复偏好：先给结论。"), "restore-memory")
    with transaction() as db:
        assistant_memory.preferences(db, user).enabled = True
    with transaction() as db:
        conversation = AssistantConversation(owner_id=user)
        db.add(conversation)
        db.flush()
        ctx = assistant_memory.context_row(db, user, conversation.id)
        ctx.checkpoint = assistant_memory.seal(user, "context", conversation.id, {"goal": "stale restore summary"})
        assistant_run = AssistantRun(
            owner_id=user,
            conversation_id=conversation.id,
            request_key="restore-assistant",
            request_hash="0" * 64,
            prompt="synthetic restore",
            connection_id=assistant_model["id"],
            connection_version=1,
            model={"name": "Synthetic", "model": "synthetic", "protocol": "responses"},
            modules=["todos"],
            session_hash="0" * 64,
            state="awaiting_approval",
        )
        db.add(assistant_run)
        db.flush()
        assistant_run.images = assistant_images.claim_images(db, user, [image_item["id"]], assistant_run.id)
        assistant_run.context = [
            {"role": "user", "content": "synthetic restore", "image_ids": [image_item["id"]]}
        ]
        assistant_call = AssistantToolCall(
            run_id=assistant_run.id,
            ordinal=1,
            provider_id="restore-call",
            name="todo_create_list",
            schema_hash="0" * 64,
            fingerprint="0" * 64,
            arguments={"name": "Never replay"},
            state="pending",
            preview={"label": "Synthetic", "approval": True},
            approval_expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        db.add(assistant_call)
        db.flush()
        assistant_ids = (assistant_run.id, assistant_call.id)
        from knowledgecenter.models import AssistantArtifact, AssistantSource
        source = AssistantSource(owner_id=user, run_id=assistant_run.id, document_id=document["id"],
            reference={"kind": "chunk", "chunk_id": chunk_id(document["id"], revision, 0), "revision": revision,
                "content_hash": checksum, "location": {"line_start": 1}, "title": "Restore source",
                "length": len(original.decode()), "text_hash": checksum})
        db.add(source)
        db.flush()
        proposed = AssistantArtifact(owner_id=user, run_id=assistant_run.id, kind="document", title="Never auto-adopt",
            payload={"body": "Unreviewed output"}, source_ids=[source.id], byte_size=32)
        adopted = AssistantArtifact(owner_id=user, run_id=assistant_run.id, kind="document", title="Saved before backup",
            payload={}, source_ids=[source.id], state="adopted", byte_size=0, receipt={"draft_id": working_copy["id"]})
        db.add_all([proposed, adopted])
        db.flush()
        result_ids = (source.id, proposed.id, adopted.id)
        from knowledgecenter.assistant_sources import capture_web
        from knowledgecenter.models import WebToolCharge
        captured = capture_web(db, assistant_run, {"items": [{"kind": "fetch", "title": "Restore web snapshot",
            "url": "https://example.com/restore", "text": "Retained external evidence", "truncated": False}]})
        web_source_id = captured["items"][0]["source_id"]
        adopted.source_ids = [*adopted.source_ids, web_source_id]
        web_charges = []
        for dispatched in (False, True):
            charge = WebToolCharge(owner_id=user, reference="restore-web-" + str(dispatched), run_id=assistant_run.id,
                connection_id=web_connection["id"], connection_version=1, operation="search", state="reserved",
                dispatched_at=datetime.now(UTC) if dispatched else None)
            db.add(charge)
            db.flush()
            web_charges.append(charge.id)
        from knowledgecenter.models import SpeechCharge
        speech_charges = []
        for state, dispatched in (("reserved", False), ("reserved", True), ("settled", True), ("adjusted", True)):
            charge = SpeechCharge(owner_id=user, connection_id=speech_connection["id"], connection_version=1,
                source_hash="a" * 64, byte_size=32044, duration_ms=1000, reserved_seconds=1,
                charged_seconds=1 if state in {"settled", "adjusted"} else 0, state=state,
                dispatched_at=datetime.now(UTC) if dispatched else None,
                result_text="Synthetic temporary transcript", result_expires_at=datetime.now(UTC) + timedelta(hours=1))
            db.add(charge)
            db.flush()
            speech_charges.append(charge.id)
        for state in ("settled", "adjusted"):
            charge = WebToolCharge(owner_id=user, reference="restore-web-" + state, run_id=assistant_run.id,
                connection_id=web_connection["id"], connection_version=1, operation="fetch", state=state,
                charged_count=1, dispatched_at=datetime.now(UTC))
            db.add(charge)
            db.flush()
            web_charges.append(charge.id)
    from knowledgecenter import account_recovery, billing, integrations, membership
    from knowledgecenter.models import (
        AccountChallenge,
        BillingAccount,
        BillingEvent,
        BillingOrder,
        BillingTransaction,
        MailDelivery,
    )

    billing_actor = Actor(user, "user:" + user, admin=True)
    integrations.save(
        billing_actor,
        "mail",
        integrations.IntegrationInput(
            smtp_host="smtp.example.com",
            from_email="restore@example.com",
            smtp_password="synthetic-restore-mail",
        ),
        str(uuid4()),
    )
    with transaction() as db:
        plan = membership.save_plan(db, billing_actor, membership.PlanInput(name="Restore billing VIP", limits=membership.Limits()))
        product = billing.save_product(
            db,
            billing_actor,
            billing.ProductInput(
                provider="apple",
                external_id="restore.monthly",
                plan_id=plan["id"],
                name="Restore subscription",
                amount="6",
                currency="CNY",
            ),
        )
        ba = billing.billing_account(db, user)
        ba.sandbox_enabled = True
        bf = billing.VerifiedFact(
            provider="apple",
            transaction_id="1000001",
            subscription_id="1000001",
            product_id=product["external_id"],
            account_token=ba.apple_token,
            amount="6",
            currency="CNY",
            period_start=datetime.now(UTC) - timedelta(days=1),
            period_end=datetime.now(UTC) + timedelta(days=29),
            observed_at=datetime.now(UTC),
        )
        billing.apply_fact(db, bf)
        db.add(
            BillingEvent(provider="apple", external_id="restore-event", kind="TEST", facts={}, state="queued")
        )
        db.add(
            BillingOrder(
                owner_id=user,
                request_key="restore-order",
                provider="apple",
                product_id=product["id"],
                snapshot={},
                state="creating",
            )
        )
        account_recovery.issue(db, db.get(User, user), "restore@example.com", "reset")
    dump = subprocess.run(
        [
            "docker",
            "exec",
            database_container,
            "pg_dump",
            "-U",
            "kc_test",
            "-d",
            engine().url.database,
            "-Fc",
            "--no-owner",
            "--no-acl",
        ],
        capture_output=True,
        check=True,
    ).stdout
    if os.environ.get("KC_EXPORT_RESTORE_FIXTURE") == "1":
        # Explicit manual Docker drill only. Nothing here reads production credentials/data.
        fixture = Path(".local/qa/restore-fixture-" + uuid4().hex[:10])
        fixture.mkdir(mode=0o700)
        (fixture / "postgres.dump").write_bytes(dump)
        shutil.copytree(settings().source_root / directory, fixture / "source" / directory)
        shutil.copyfile(tmp_path / "recovery.json", fixture / "vault-recovery.json")
        (fixture / "vault-recovery.json").chmod(0o600)
        state = {
            "label": "验收·合成数据 local-restore",
            "owner_id": user,
            "book_id": book,
            "library_id": library,
            "running_todo_id": item["id"],
            "run": run,
            "balances": {"恢复账户": "87.70", "恢复工资卡": "99.00", "恢复公积金": "12.00"},
            "secret_id": secret["id"],
            "documents": {"restore.txt": document["id"]},
        }
        (fixture / "state.json").write_text(json.dumps(state))
        (fixture / "state.json").chmod(0o600)
        with transaction() as db:
            chunks = [
                {"id": chunk.id, "document_id": document["id"], "library_id": library, "revision": revision}
                for chunk in db.scalars(select(Chunk))
            ]
            schema = db.scalar(text("SELECT version_num FROM alembic_version"))
            postgres_major = int(db.scalar(text("SHOW server_version_num"))) // 10000
        (fixture / "chunks.json").write_text(json.dumps(chunks))
        (fixture / "manifest.json").write_text(
            json.dumps(
                {
                    "format": 1,
                    "checkpoint_id": fixture.name,
                    "kind": "full",
                    "storage_mode": "filesystem",
                    "machine_key_included": False,
                    "model_revision": settings().embedding_revision,
                    "collection": settings().collection,
                    "schema_revision": schema,
                    "postgres_major": postgres_major,
                    "postgres_dump_sha256": hashlib.sha256(dump).hexdigest(),
                }
            )
        )
        Path(".local/qa/restore-fixture-path.txt").write_text(str(fixture.resolve()))
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        info = tarfile.TarInfo("postgres.dump")
        info.size = len(dump)
        tar.addfile(info, io.BytesIO(dump))
        tar.add(settings().source_root / directory, arcname="source/" + directory)
    key = X25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    private = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    ciphertext = io.BytesIO()
    encrypt(io.BytesIO(archive.getvalue()), ciphertext, public)
    assert (
        original not in ciphertext.getvalue()
        and b"SYNTHETIC_ONLY_NO_ACCOUNT_20261012" not in ciphertext.getvalue()
    )
    restored_archive = io.BytesIO()
    decrypt(io.BytesIO(ciphertext.getvalue()), restored_archive, private)
    stage = tmp_path / "isolated-restore"
    stage.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(restored_archive.getvalue())) as tar:
        assert not any("machine" in name or "recovery.json" in name for name in tar.getnames())
        tar.extractall(stage, filter="data")
    name = "kc_restore_" + uuid4().hex[:10]
    source_url = engine().url
    admin = create_engine(source_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as db:
        db.execute(text("CREATE DATABASE " + name))
    try:
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                database_container,
                "pg_restore",
                "-U",
                "kc_test",
                "-d",
                name,
                "--no-owner",
                "--no-acl",
            ],
            input=(stage / "postgres.dump").read_bytes(),
            capture_output=True,
            check=True,
        )
        engine().dispose()
        engine.cache_clear()
        vault_engine().dispose()
        vault_engine.cache_clear()
        with monkeypatch.context() as patch:
            patch.setattr(
                settings(),
                "database_url",
                source_url.set(database=name).render_as_string(hide_password=False),
            )
            patch.setattr(settings(), "environment", "restore")
            patch.setattr(settings(), "source_root", stage / "source")
            patch.setattr(settings(), "vault_machine_key_file", stage / "new-machine.json")
            assert fence_restored_work() == 1
            with transaction() as db:
                assert not db.get(BillingAccount, user).sandbox_enabled
                assert db.scalar(select(BillingTransaction)).amount == 6
                assert db.scalar(select(BillingOrder)).state == "unknown"
                assert db.scalar(select(BillingEvent)).state == "needs_review"
                assert all(r.used_at for r in db.scalars(select(AccountChallenge)))
                assert all(r.payload is None for r in db.scalars(select(MailDelivery)))
                assert db.scalar(select(func.count()).select_from(WebSession)) == 0
                restored_draft = invoke(db, Actor(user, "restore-draft-check"), "article_read_draft", {
                    "draft_id": working_copy["id"], "account_id": user})
                assert restored_draft["body"] == "Synthetic working copy retained independently of the published original."
                assert restored_draft["state"] == "active" and restored_draft["version"] == working_copy["version"]
                restored_version = invoke(db, Actor(user, "restore-version-check"), "kb_read_source_version", {
                    "document_id": document["id"], "version_id": source_history["items"][0]["id"]})
                assert restored_version["article"]["body"] == original.decode()
                if saved_blocks:
                    verify_block_restore(db, user, saved_blocks)
                assert db.get(User,user).theme_color == "#7656a6"
                assert db.get(User,user).theme_mode == "system"
                assert db.get(User,user).theme_version == 2
                assert db.get(AssistantRun, assistant_ids[0]).state == "interrupted"
                restored_proposal = db.get(AssistantArtifact, result_ids[1])
                assert restored_proposal.state == "expired" and not restored_proposal.payload and restored_proposal.byte_size == 0
                restored_adopted = db.get(AssistantArtifact, result_ids[2])
                assert restored_adopted.state == "adopted" and restored_adopted.receipt["draft_id"] == working_copy["id"]
                assert db.get(AssistantSource, result_ids[0]).reference["text_hash"] == checksum
                assert db.get(AssistantSource, web_source_id).reference["text"] == "Retained external evidence"
                assert db.get(WebToolCharge, web_charges[0]).state == "settled"
                assert db.get(WebToolCharge, web_charges[1]).state == "unknown"
                assert db.get(WebToolCharge, web_charges[0]).charged_count == 0
                for charge_id, state in zip(speech_charges, ("settled", "unknown", "settled", "adjusted"), strict=True):
                    charge = db.get(SpeechCharge, charge_id)
                    assert charge.state == state and charge.result_text is None and charge.result_expires_at is None
                    assert charge.charged_seconds == (1 if charge_id in speech_charges[2:] else 0)
                for charge_id, state in zip(web_charges[2:], ("settled", "adjusted"), strict=True):
                    assert db.get(WebToolCharge, charge_id).state == state
                    assert db.get(WebToolCharge, charge_id).charged_count == 1
                assert web_source_id in restored_adopted.source_ids
                assert not db.get(AssistantMemorySettings, user).enabled
                assert not db.get(AssistantContext, conversation.id)
                restored_image = db.get(AssistantImage, image_item["id"])
                assert restored_image.content == image_content
                assert restored_image.run_id == assistant_ids[0] and restored_image.owner_id == user
                assert assistant_operations.policy(db).max_running == 3
                assert db.get(MembershipPlan, membership.FREE_ID).limits["assistant_storage_bytes"] == 1234567
                assert db.get(AssistantRun, assistant_ids[0]).images == [image_item]
                assert db.get(AssistantToolCall, assistant_ids[1]).state == "canceled"
                assert db.get(Client, access["id"]).revoked_at is not None
                task = db.get(Todo, item["id"])
                assert task.status == "blocked" and task.generation > run["generation"]
                assert db.get(TodoRun, run["run_id"]).state == "restore_needs_review"
                restored_schedule = db.get(CalendarSchedule, schedule["id"])
                assert restored_schedule.paused and "恢复" in restored_schedule.pause_reason
                restored = invoke(db, Actor(user, "user:" + user), "finance_list_accounts", {})
                assert next(row for row in restored["items"] if row["id"] == account)["balance"] == "87.70"
                assert db.get(CalendarSchedule, salary_plan["id"]).paused
                assert db.get(Salary, pending_salary["id"]).state == "pending"
                assert db.get(Salary, wage["id"]).state == "confirmed"
                assert next(r for r in restored["items"] if r["id"] == salary_cash)["balance"] == "99.00"
                assert next(r for r in restored["items"] if r["id"] == salary_fund)["balance"] == "12.00"
                evidence = invoke(
                    db,
                    Actor(user, "user:" + user),
                    "kb_read_document",
                    {"document_id": document["id"], "revision": revision},
                )
                assert evidence["items"][0]["text"] == original.decode()
                assert evidence["search_enabled"] is not reading_only
                if reading_only:
                    assert evidence["favorite"] and evidence["labels"] == ["restore-only"]
                    with pytest.raises(Problem, match="未开放给检索与 AI"):
                        invoke(db, Actor(user, "synthetic-machine", kind="ai", scopes={"kb:read": [library]}), "kb_read_document", {"document_id": document["id"]})
            with transaction(vault=True) as db:
                restore_machine(db, tmp_path / "recovery.json", stage / "new-machine.json")
            with transaction(vault=True) as db:
                recovered = invoke(
                    db, Actor(user, "user:" + user), "secrets_view", {"secret_id": secret["id"]}
                )
                assert recovered["password"] == "SYNTHETIC_ONLY_NO_ACCOUNT_20261012"
            with pytest.raises(Problem, match="恢复环境"):
                integrations.get("mail", allow_disabled=True)
            with monkeypatch.context() as offline:
                offline.setattr(settings(), "environment", "test")
                mail = integrations.get("mail", allow_disabled=True)
                assert not mail["enabled"] and mail["smtp_password"] == "synthetic-restore-mail"
            restored_model = assistant_config.get_connection(assistant_model["id"], allow_disabled=True)
            with transaction() as db:
                remembered_row = db.get(AssistantMemory, remembered["id"])
                assert assistant_memory.unseal(user, "memory", remembered_row.id, remembered_row.envelope) == "合成恢复偏好：先给结论。"
            assert not restored_model["enabled"] and restored_model["version"] == 2
            assert restored_model["api_key"] == "synthetic-restore-provider-key"
            restored_web = assistant_config.get_connection(web_connection["id"], allow_disabled=True)
            restored_speech = assistant_config.get_connection(speech_connection["id"], allow_disabled=True)
            assert not restored_speech["enabled"] and restored_speech["version"] == 2
            assert restored_speech["api_key"] == "synthetic-restore-speech-key"
            assert not restored_web["enabled"] and restored_web["version"] == 2
            assert restored_web["api_key"] == "synthetic-restore-web-key"
            restored_mcp = assistant_config.get_connection(personal_mcp["id"], owner_id=user, allow_disabled=True)
            assert not restored_mcp["enabled"] and restored_mcp["version"] == 2
            assert restored_mcp["visibility"] == "private"
            assert restored_mcp["api_key"] == "synthetic-restore-private-mcp"
            with transaction(vault=True) as db:
                from knowledgecenter.models import AssistantConnection
                assert db.get(AssistantConnection, personal_mcp["id"]).owner_id == user
                embedding_row = db.get(EmbeddingProfile, embedding_model["id"])
                assert embedding_row.tested_version is None
                assert embedding_config.decrypt(db, embedding_row) == "synthetic-restore-embedding-key"
            with transaction() as db:
                assert not db.get(EmbeddingBinding, "knowledge").cloud_enabled
            assert (
                stage / "source" / directory / ".versions" / checksum / "original"
            ).read_bytes() == original
            engine().dispose()
            engine.cache_clear()
            vault_engine().dispose()
            vault_engine.cache_clear()
    finally:
        # A failed assertion must not leave cached engines pointing at the dropped restore DB.
        engine().dispose()
        engine.cache_clear()
        vault_engine().dispose()
        vault_engine.cache_clear()
        with admin.connect() as db:
            db.execute(text("DROP DATABASE " + name + " WITH (FORCE)"))
        admin.dispose()
    report = {
        "environment": "isolated local PostgreSQL synthetic fixture",
        "elapsed_seconds": round(time.monotonic() - tick, 3),
        "encrypted_checkpoint": True,
        "database_restored": True,
        "balance": "87.70",
        "immutable_original": True,
        "old_sessions_and_clients_revoked": True,
        "execution_fenced": True,
        "assistant_connections_disabled_approvals_fenced": True,
        "assistant_key_recovered_without_old_machine": True,
        "embedding_key_recovered_and_cloud_disabled": True,
        "vault_recovered_without_old_machine_key": True,
    }
    path = Path(".local/qa/local-restore-drill.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
