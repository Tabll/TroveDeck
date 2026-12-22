"""Authenticated original-file transport; content is never served as active HTML."""

import hashlib
from pathlib import PurePosixPath

from fastapi import APIRouter, File, Form, Request, UploadFile
from sqlalchemy import select

from .common import Problem, audit, idempotent
from .config import settings
from .db import transaction
from .knowledge import (
    document_get,
    document_info,
    ingest_path,
    library_get,
    safe_relative,
    writable_path,
)
from .models import Library, Revision

router = APIRouter(prefix="/api/v1")


@router.post("/libraries/{library_id}/upload")
def upload(
    library_id: str,
    request: Request,
    file: UploadFile = File(...),
    replace_document_id: str | None = Form(None),
    expected_hash: str | None = Form(None),
    search_enabled: bool = Form(True),
    parent_id: str | None = Form(None),
):
    from .app import actor_for
    from .storage import archive, check_library, current, fence, library_key, read_original

    name = safe_relative(file.filename or "")
    if "/" in name or "\\" in name:
        raise Problem("invalid_path", "上传只接受文件名")
    try:
        with transaction() as db:
            actor = actor_for(db, request, write=True)
            library_get(db, actor, library_id, "kb:write")
            fence(db, write=True)
        raw = file.file.read(settings().upload_max_bytes + 1)
        if len(raw) > settings().upload_max_bytes:
            raise Problem("file_too_large", "单个文件最大 50 MiB", 413)
        checksum = hashlib.sha256(raw).hexdigest()
        with transaction() as db:
            actor = actor_for(db, request, write=True)
            store = current(db, write=True)
            db.scalar(select(Library).where(Library.id == library_id).with_for_update())
            library = library_get(db, actor, library_id, "kb:write")
            replacing = (
                document_get(db, actor, replace_document_id, "kb:write") if replace_document_id else None
            )
            if replacing:
                if replacing.library_id != library_id:
                    raise Problem("not_found", "目标不在此资料库", 404)
                if PurePosixPath(name).suffix.lower() != PurePosixPath(replacing.source_path).suffix.lower():
                    raise Problem("format_changed", "更新原件须保持相同文件格式")
                name = replacing.source_path
            else:
                from .document_workspace import validate_parent
                validate_parent(db, actor, library_id, parent_id)

            def publish():
                from .document_versions import snapshot

                writable_path(db, library_id, name)
                check_library(store, library)
                if replacing and replacing.content_hash != expected_hash:
                    raise Problem("version_conflict", "原件已经变化，请刷新后核对", 409)
                target = library_key(library, name)
                previous = store.read(target, missing=True)
                previous_hash = hashlib.sha256(previous).hexdigest() if previous is not None else None
                if replacing:
                    if previous_hash not in {expected_hash, checksum}:
                        raise Problem("source_changed", "原件在外部变化，请先核对", 409)
                    if previous_hash == expected_hash:
                        archive(db, library, previous, expected_hash)
                    else:
                        previous = read_original(db, library, name, checksum=expected_hash, revision=True)
                    snapshot(db, replacing, previous, actor, kind="baseline")
                elif previous is not None and previous_hash != checksum:
                    raise Problem("filename_conflict", "同名文件内容不同，请重命名后上传", 409)
                from .membership import check_document
                check_document(db, library, name, checksum, len(raw))
                store.put(target, raw)
                doc = ingest_path(db, library, name, checksum, len(raw), search_enabled=search_enabled, parent_id=parent_id)
                if replacing:
                    doc.lifecycle_version += 1
                snapshot(db, doc, raw, actor, kind="upload")
                library.scan_generation += 1
                audit(db, actor, "kb.upload", doc.id, bytes=len(raw))
                return document_info(doc)

            return idempotent(
                db,
                actor,
                "kb_upload",
                {
                    "library_id": library_id,
                    "name": name,
                    "sha256": checksum,
                    "replace_document_id": replace_document_id,
                    "expected_hash": expected_hash,
                    "search_enabled": search_enabled,
                    "parent_id": parent_id,
                },
                request.headers.get("idempotency-key"),
                publish,
            )
    finally:
        file.file.close()


@router.get("/documents/{document_id}/original")
def original(document_id: str, request: Request, revision: str | None = None, current: bool = False, source_version: str | None = None):
    from urllib.parse import quote

    from fastapi.responses import Response

    from .app import actor_for
    from .storage import read_original

    if source_version and (revision or current):
        raise Problem("ambiguous_version", "请只选择一种原件版本参数", 422)
    with transaction() as db:
        actor = actor_for(db, request)
        doc = document_get(db, actor, document_id)
        library = library_get(db, actor, doc.library_id)
        version = revision or (None if current else doc.active_revision)
        checksum = doc.content_hash
        if source_version:
            from .document_policy import human_only
            from .document_versions import descriptor, raw_version
            from .storage import fence
            human_only(actor)
            fence(db)
            item = descriptor(db, doc, source_version)
            raw = raw_version(db, library, doc, item)
        elif version:
            record = db.scalar(
                select(Revision).where(Revision.document_id == doc.id, Revision.revision == version)
            )
            if not record or not record.content_hash:
                raise Problem("version_original_unavailable", "此版本的原件尚无可用归档", 404)
            checksum = record.content_hash
        if not source_version:
            raw = read_original(db, library, doc.source_path, checksum=checksum, revision=bool(version))
        audit(db, actor, "kb.download", doc.id, revision=version, source_version=source_version)
        extension = PurePosixPath(doc.source_path).suffix
        filename = doc.title if doc.title.lower().endswith(extension.lower()) else doc.title + extension
        return Response(
            raw,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "Cache-Control": "no-store",
            },
        )
