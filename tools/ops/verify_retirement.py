"""Read back the approved synthetic retirement without modifying business data."""

import datetime
import hashlib
import json
import subprocess
from pathlib import Path
from uuid import UUID

root = Path("/srv/knowledgecenter")
stage = root / "reports/acceptance"
state = json.loads((stage / "state.json").read_text())
plan = json.loads((stage / "retirement-plan.json").read_text())
receipt = json.loads((stage / "retirement.json").read_text())
assert receipt["database_and_vectors_retired"] and receipt["originals_archived"]
assert receipt["counts"] == plan["counts"]


def literal(value):
    return "'" + str(UUID(value)) + "'"


def ids(values):
    assert values
    return ",".join(literal(value) for value in values)


queries = {}
for table, key in (
    ("todo_items", "todo_ids"),
    ("transactions", "transaction_ids"),
    ("accounts", "account_ids"),
    ("documents", "document_ids"),
    ("chunks", "chunk_ids"),
):
    queries[table + "_remaining"] = f"SELECT count(*) FROM {table} WHERE id IN ({ids(plan[key])})"
for table, key in (("books", "book_id"), ("libraries", "library_id"), ("todo_lists", "list_id")):
    queries[table + "_remaining"] = f"SELECT count(*) FROM {table} WHERE id={literal(state[key])}"
owner = literal(state["owner_id"])
secret = literal(state["secret_id"])
queries.update(
    user_retained=f"SELECT count(*) FROM users WHERE id={owner}",
    default_book_retained=f"SELECT count(*) FROM books WHERE owner_id={owner} AND name='个人账本'",
    default_library_retained=f"SELECT count(*) FROM libraries WHERE owner_id={owner} AND name='个人资料'",
    inbox_retained=f"SELECT count(*) FROM todo_lists WHERE owner_id={owner} AND name='收集箱'",
    vault_retained=f"SELECT count(*) FROM vault.vaults WHERE owner_id={owner} AND NOT suspended",
    secret_hidden=f"SELECT count(*) FROM vault.secret_items WHERE id={secret} AND deleted_at IS NOT NULL AND version=2",
    secret_versions_retained=f"SELECT count(*) FROM vault.secret_versions WHERE secret_id={secret}",
    client_revoked=f"SELECT count(*) FROM clients WHERE id={literal(state['client_id'])} AND revoked_at IS NOT NULL",
    retirement_audit=f"SELECT count(*) FROM audit_events WHERE owner_id={owner} AND action='acceptance.retired' AND object_id={literal(state['library_id'])}",
    previous_audits_retained=f"SELECT count(*) FROM audit_events WHERE owner_id={owner} AND action<>'acceptance.retired'",
)
sql = "SELECT json_build_object(" + ",".join(f"'{key}',({query})" for key, query in queries.items()) + ")"
database = json.loads(
    subprocess.check_output(
        [
            "docker",
            "exec",
            "knowledgecenter-postgres-1",
            "psql",
            "-X",
            "-A",
            "-t",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "kc_owner",
            "-d",
            "knowledgecenter",
            "-c",
            sql,
        ],
        text=True,
    )
)
assert all(value == 0 for key, value in database.items() if key.endswith("_remaining"))
assert all(value >= 1 for key, value in database.items() if not key.endswith("_remaining"))

collections = ["kb_chunks_bgem3_v1", "kb_chunks_bgem3_acceptance20261012"]
code = (
    "import json;from knowledgecenter.knowledge import qdrant;c=qdrant();"
    f"names={collections!r};ids={plan['chunk_ids']!r};"
    "assert all(c.collection_exists(name) for name in names);"
    "print(json.dumps({name:len(c.retrieve(name,ids=ids,with_payload=False,with_vectors=False)) "
    "for name in names}))"
)
vectors = json.loads(
    subprocess.check_output(
        ["docker", "exec", "knowledgecenter-kb-service-1", "python", "-c", code], text=True
    )
)
assert all(value == 0 for value in vectors.values())
directory = str(UUID(plan["source_directory"]))
archive = stage / "retired-source" / directory
assert not (root / "source" / directory).exists() and archive.is_dir()
originals = 0
for name in state["documents"]:
    path = archive / name
    assert not path.is_symlink()
    assert (
        hashlib.sha256(path.read_bytes()).digest()
        == hashlib.sha256((stage / "corpus" / name).read_bytes()).digest()
    )
    originals += 1
assert originals == 10 and (archive / ".versions").is_dir()
checkpoint = root / "backups/full-20261011T185217Z-8f960185.kcb"
with checkpoint.open("rb") as source:
    checkpoint_hash = hashlib.file_digest(source, "sha256").hexdigest()
assert checkpoint_hash == "3513bfe09f611ef06d53497ffa61be65aa4a6adaffeae95ca9c6075e077275da"

services = {}
for name in ("kb-service", "kb-worker", "kb-models", "postgres", "qdrant"):
    raw = json.loads(subprocess.check_output(["docker", "inspect", "knowledgecenter-" + name + "-1"]))[0]
    info = raw["State"]
    services[name] = {
        "status": info["Status"],
        "health": info.get("Health", {}).get("Status"),
        "oom": info["OOMKilled"],
        "image": raw["Image"],
    }
    assert info["Status"] == "running" and not info["OOMKilled"]
    assert services[name]["health"] in (None, "healthy")

units = {}
for unit in ("knowledgecenter-backup.timer", "knowledgecenter-backup.service"):
    text = subprocess.check_output(
        [
            "systemctl",
            "show",
            unit,
            "-p",
            "ActiveState",
            "-p",
            "SubState",
            "-p",
            "UnitFileState",
            "-p",
            "LastTriggerUSec",
            "-p",
            "NextElapseUSecRealtime",
            "-p",
            "Result",
            "-p",
            "ExecMainStatus",
            "-p",
            "ExecMainStartTimestamp",
            "-p",
            "ExecMainExitTimestamp",
        ],
        text=True,
    )
    units[unit] = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
backup = json.loads((root / "backups/status.json").read_text())
assert backup["status"] == "success"
timer = units["knowledgecenter-backup.timer"]
service = units["knowledgecenter-backup.service"]
assert timer["ActiveState"] == "active" and timer["UnitFileState"] == "enabled"
assert timer["LastTriggerUSec"] and timer["LastTriggerUSec"] == service["ExecMainStartTimestamp"]
assert service["Result"] == "success" and service["ExecMainStatus"] == "0"
result = {
    "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "status": "passed",
    "retirement": receipt,
    "database": database,
    "retired_vectors_remaining": vectors,
    "archived_originals_verified": originals,
    "checkpoint_retained_sha256": checkpoint_hash,
    "services": services,
    "backup_units": units,
    "latest_backup": backup,
}
(stage / "retirement-verification.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result))
