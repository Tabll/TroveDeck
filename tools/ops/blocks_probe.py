"""Verify nonempty 0028 -> 0029 with separate application and vault roles in a disposable container."""

import hashlib
import json
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text

from knowledgecenter import actions, app, vault  # noqa: F401 - app registers the same tools as REST.
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import Document, DocumentContentUsage, KeySlot, Library, uid
from knowledgecenter.storage import archive, current, library_key, read_original

cfg = settings()
if (
    not __debug__
    or cfg.environment != "development"
    or str(engine().url) != "postgresql+psycopg://kc_assistant_probe@postgres/kc_assistant_probe"
    or cfg.vault_database_url
    or cfg.storage_mode != "local-pilot"
    or cfg.source_root != Path("/tmp/source")
    or cfg.data_root != Path("/tmp/data")
    or cfg.vault_machine_key_file != Path("/tmp/machine.json")
    or inspect(engine()).get_table_names()
):
    raise SystemExit("Requires a fresh isolated verify_assistant_runtime container")

config = Config("/app/alembic.ini")
cfg.source_root.mkdir()
vault.save_private(
    cfg.vault_machine_key_file,
    {"format_version": 1, "machine_key_id": uid(), "key": vault.encoded(os.urandom(32))},
)
command.upgrade(config, "0028")
owner = create_user("blocks-probe", "synthetic-blocks-password")
with transaction(vault=True) as db:
    vault.initialize(db, owner, Path("/tmp/recovery.json"))
    keys = {r.id: r.ciphertext for r in db.scalars(select(KeySlot))}
    assert keys

raw = b"<article><p>Project {{name}}</p><p>Before upgrade</p></article>"
checksum = hashlib.sha256(raw).hexdigest()
doc_id, version_id, draft_id = uid(), uid(), uid()
with transaction() as db:
    library = db.scalar(select(Library).where(Library.owner_id == owner))
    space = library.id
    doc = Document(
        id=doc_id,
        library_id=space,
        title="Project",
        source_path="project.html",
        content_hash=checksum,
        byte_size=len(raw),
        status="ready",
    )
    db.add(doc)
    db.flush()
    db.add(DocumentContentUsage(document_id=doc.id, content_hash=checksum, byte_size=len(raw)))
    current(db, write=True).put(library_key(library, doc.source_path), raw)
    archive(db, library, raw, checksum)
    # Populate the old schema without referencing the new nullable columns.
    params = dict(doc=doc_id, version=version_id, draft=draft_id, owner=owner, library=space)
    db.execute(
        text("""
        INSERT INTO document_versions (id, document_id, content_hash, title, byte_size, kind, created_at)
        SELECT :version, id, content_hash, title, byte_size, 'created', now() FROM documents WHERE id=:doc
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO article_drafts (id,owner_id,library_id,document_id,title,source_url,body,format,
            search_enabled,base_hash,base_version,version,state,byte_size,created_at,updated_at)
        SELECT :draft,:owner,:library,id,title,'','Private','html',true,content_hash,lifecycle_version,
            1,'active',7,now(),now() FROM documents WHERE id=:doc
    """),
        params,
    )
    for sql in (
        "CREATE ROLE kc_probe_app LOGIN",
        "CREATE ROLE kc_probe_vault LOGIN",
        "GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app,kc_probe_vault",
        "GRANT USAGE ON SCHEMA public TO kc_probe_app,kc_probe_vault",
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app",
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO kc_probe_app",
        "REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app",
        "GRANT USAGE ON SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_probe_vault",
    ):
        db.execute(text(sql))

command.upgrade(config, "0029")
cfg.database_url = "postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
cfg.vault_database_url = "postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
for connection in (engine, vault_engine):
    connection().dispose()
    connection.cache_clear()
cfg.environment = "test"
tables = ("public.page_templates", "public.document_links", "public.template_uses")
with transaction() as db:
    assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
    for table in tables:
        for grant in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert db.scalar(text("SELECT has_table_privilege(current_user,:t,:p)"), {"t": table, "p": grant})
    library = db.get(Library, space)
    for revision in (False, True):
        assert read_original(db, library, "project.html", checksum=checksum, revision=revision) == raw
with transaction(vault=True) as db:
    assert keys == {r.id: r.ciphertext for r in db.scalars(select(KeySlot))}
    for table in (*tables, "public.article_drafts", "public.document_versions"):
        assert not db.scalar(text("SELECT has_table_privilege(current_user,:t,'SELECT')"), {"t": table})


def invoke(name, /, **payload):
    with transaction() as db:
        return actions.invoke(
            db,
            Actor(owner, "user:" + owner, admin=True),
            name,
            payload,
            uid() if actions.registry[name].write else None,
        )


original = invoke("kb_read_blocks", document_id=doc_id)
assert original["version_id"] == version_id and original["content_hash"] == checksum
ids = [row["block_id"] for row in original["items"]]
assert len(ids) == 2
template = invoke(
    "kb_save_template",
    document_id=doc_id,
    expected_hash=checksum,
    expected_version=original["lifecycle_version"],
    name="Project",
)
draft = invoke(
    "kb_use_template", template_id=template["id"], template_version=1, values={"name": "Demo"}, title="Copy"
)
assert draft["state"] == "active" and not draft["document_id"]
url = f"/app/knowledge?id={doc_id}&block={ids[1]}&embed=1"
source = invoke(
    "kb_create_article", library_id=space, title="Reference", body=f'<p><a href="{url}">Read</a></p>'
)
body = invoke("kb_read_article", document_id=doc_id, with_blocks=True)["body"]
invoke(
    "kb_update_article",
    document_id=doc_id,
    expected_hash=checksum,
    expected_version=original["lifecycle_version"],
    title="Project",
    body=body.replace("Before upgrade", "After upgrade"),
)
assert ids == [row["block_id"] for row in invoke("kb_read_blocks", document_id=doc_id)["items"]]
assert invoke("kb_document_links", document_id=source["id"])["items"][0]["excerpt"] == "After upgrade"
assert (
    invoke("kb_document_links", document_id=doc_id, direction="incoming")["items"][0]["document_id"]
    == source["id"]
)
legacy = invoke("article_read_draft", account_id=owner, draft_id=draft_id)
assert legacy["body"] == "Private" and legacy["version"] == 1 and legacy["base_changed"]
print(
    json.dumps(
        {
            "schema_from": "0028",
            "schema_to": "0029",
            "nonempty_migration": True,
            "role_split": True,
            "preserved_keys_and_originals": True,
            "private_draft_conflict": True,
            "stable_blocks_and_backlinks": True,
            "template_copy": True,
        }
    )
)
