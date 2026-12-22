"""Reading by a person and retrieval by a model are separate document capabilities."""

from sqlalchemy import text

from .common import Problem

LOCK = 62002217
POLICY_WRITES = {"kb_update_document", "kb_update_documents"}


def fence(db, *, exclusive=False):
    function = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
    db.execute(text(f"SELECT {function}(:key)"), {"key": LOCK})


def machine_reader(actor):
    return actor.kind in {"ai", "assistant"}


def check_read(actor, document):
    if machine_reader(actor) and not document.search_enabled:
        raise Problem("not_found", "文档不存在或未开放给检索与 AI", 404)
    scope = actor.document_scope or {}
    if (scope.get("mode") == "documents" and document.id not in scope.get("document_ids", [])) or (
        scope.get("mode") == "libraries" and document.library_id not in scope.get("library_ids", [])
    ):
        raise Problem("not_found", "文档不在本轮资料范围内", 404)


def scoped_documents(actor):
    from .models import Document
    scope = actor.document_scope or {}
    if scope.get("mode") == "documents":
        return Document.id.in_(scope.get("document_ids", []))
    if scope.get("mode") == "libraries":
        return Document.library_id.in_(scope.get("library_ids", []))
    return True


def human_only(actor):
    if actor.kind != "human":
        raise Problem("human_required", "文档组织和检索设置需要本人操作", 403)
