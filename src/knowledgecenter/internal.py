import secrets
from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Request
from pydantic import ConfigDict, Field
from sqlalchemy import select

from . import embedding, embedding_migrations, embedding_provider, error_reporting
from .actions import Input
from .common import Problem, fields
from .config import settings
from .db import transaction
from .knowledge import ingest_path, safe_relative
from .models import Chunk, Document, EmbeddingMigration, Job, Library, Revision, now, uid
from .parsers import check_secret
from .storage import archive, current, fence, read_original

router = APIRouter(prefix="/internal/v1")


def worker_auth(request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    try:
        expected = settings().worker_token_file.read_text().strip()
    except OSError:
        raise Problem("worker_unavailable", "内部身份未配置", 503) from None
    if not token or not secrets.compare_digest(token, expected):
        raise Problem("forbidden", "内部身份无效", 403)


@router.post("/worker-error")
def worker_error(data: error_reporting.WorkerError, request: Request):
    worker_auth(request)
    error_reporting.worker_error(data)
    return {"ok": True}


@router.get("/libraries")
def libraries(request: Request):
    worker_auth(request)
    with transaction() as db:
        binding = fence(db)
        if binding.migration_id or embedding.fence(db).migration_id:
            return {"items": []}
        return {
            "items": [
                {
                    **fields(x, "id", "directory", "source_id", "scan_generation"),
                    "proxied": bool(binding.connection_id or binding.namespace),
                    "storage_version": binding.version,
                }
                for x in db.scalars(select(Library))
            ]
        }


class ScanFile(Input):
    path: str
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    size: int = Field(ge=0, le=50 * 1024 * 1024)


class Scan(Input):
    scan_id: str = Field(min_length=36, max_length=36)
    library_id: str
    source_id: str
    healthy: bool
    scan_generation: int = Field(default=0, ge=0)
    storage_version: int = Field(default=0, ge=0)
    files: list[ScanFile] = Field(default_factory=list, max_length=100000)


@router.post("/scan")
def scan(data: Scan, request: Request):
    worker_auth(request)
    with transaction() as db:
        binding = fence(db)
        if (
            binding.migration_id
            or embedding.fence(db).migration_id
            or (data.storage_version and data.storage_version != binding.version)
        ):
            return {"ok": True, "paused": True}
        if (binding.connection_id or binding.namespace) and not data.storage_version:
            return {"ok": True, "stale": True}
        library = db.scalar(select(Library).where(Library.id == data.library_id).with_for_update())
        if not library:
            raise Problem("not_found", "来源不存在", 404)
        if data.scan_id == library.last_scan_id:
            return {"ok": True, "replayed": True}
        if data.scan_generation != library.scan_generation:
            return {"ok": True, "stale": True}
        try:
            current(db)
        except Problem:
            library.online = False
            return {"ok": True, "paused": True}
        if not data.healthy or library.source_id != data.source_id:
            library.online = False
            return {"ok": True, "paused": True}
        present = set()
        incoming = {file.path for file in data.files}
        existing_docs = db.scalars(select(Document).where(Document.library_id == library.id)).all()
        existing_paths = {doc.source_path for doc in existing_docs}
        missing = defaultdict(list)
        for doc in existing_docs:
            if doc.source_path not in incoming and (not doc.deleted_at or doc.trashed_at):
                missing[doc.content_hash].append(doc)
        fresh_counts = Counter(item.sha256 for item in data.files if item.path not in existing_paths)
        # A unique rename preserves references. Ambiguous duplicates remain independent documents.
        for file in data.files:
            matches = missing[file.sha256]
            if file.path not in existing_paths and len(matches) == fresh_counts[file.sha256] == 1:
                doc = matches[0]
                doc.source_path, doc.title, doc.missing_scans = file.path, file.path.rsplit("/", 1)[-1], 0
                # Renaming a trashed file does not change the owner's restore decision.
                if not doc.trashed_at:
                    doc.lifecycle_version += 1
                library.scan_generation += 1
        db.flush()
        prior = {doc.source_path: doc.content_hash for doc in existing_docs}
        for file in data.files:
            path = safe_relative(file.path)
            if path in present:
                raise Problem("duplicate_path", "扫描含重复路径")
            present.add(path)
            doc = ingest_path(db, library, path, file.sha256, file.size)
            if path in prior and not doc.trashed_at and prior[path] != doc.content_hash:
                doc.lifecycle_version += 1
        for doc in db.scalars(
            select(Document).where(Document.library_id == library.id, Document.deleted_at.is_(None))
        ):
            if doc.source_path not in present:
                doc.missing_scans += 1
                if doc.missing_scans >= 3:
                    doc.deleted_at, doc.status = now(), "deleted"
            else:
                doc.missing_scans = 0
        library.online, library.scanned_at, library.last_scan_id = True, now(), data.scan_id
        return {"ok": True, "files": len(present)}


@router.post("/jobs/claim")
def claim(request: Request):
    worker_auth(request)
    with transaction() as db:
        fence(db)
        model_binding = embedding.fence(db)
        embedding_migrations.refresh(
            db, db.get(EmbeddingMigration, model_binding.migration_id) if model_binding.migration_id else None
        )
    with transaction() as db:
        binding = fence(db)
        model_binding = embedding.fence(db)
        if binding.migration_id:
            return {"job": None}
        if model_binding.migration_id:
            migration = db.get(EmbeddingMigration, model_binding.migration_id)
            if migration.state != "running":
                return {"job": None}
            condition = Job.embedding_migration_id == migration.id
            target = migration.destination
        else:
            condition = Job.embedding_migration_id.is_(None) & Library.online.is_(True)
            target = model_binding.current
        job = db.scalar(
            select(Job)
            .join(Document)
            .join(Library)
            .where(condition, Job.state == "queued", Document.deleted_at.is_(None))
            .order_by(Document.search_enabled, Job.created_at)
            .limit(1)
        )
        if not job:
            return {"job": None}
        doc = db.get(Document, job.document_id)
        if not doc:
            return {"job": None}
        library = db.scalar(
            select(Library).where(Library.id == doc.library_id).with_for_update(skip_locked=True)
        )
        if not library:
            return {"job": None}
        job = db.scalar(
            select(Job).where(Job.id == job.id).with_for_update().execution_options(populate_existing=True)
        )
        if not job or job.state != "queued":
            return {"job": None}
        db.refresh(doc)
        if doc.deleted_at:
            job.state = "superseded"
            return {"job": None}
        if not library.online and not job.embedding_migration_id:
            return {"job": None}
        if not doc.search_enabled:
            if job.embedding_migration_id:
                job.state, job.error_code = "failed", "embedding_source_changed"
                return {"job": None}
            target = embedding.reading_descriptor()
        else:
            embedding.require_cloud(model_binding, target)
            if target["profile_id"] is None and settings().environment != "test":
                import httpx
                # Model availability never blocks local, reading-only parsing.
                httpx.get(settings().model_url + "/healthz", timeout=5).raise_for_status()
        job.state, job.lease_token, job.lease_until, job.attempts = (
            "running",
            uid(),
            now() + timedelta(minutes=5),
            job.attempts + 1,
        )
        if not job.embedding_migration_id:
            job.embedding_context = {"target": target, "binding_version": model_binding.version}
            doc.status = "processing"
        else:
            context = job.embedding_context
            if (
                doc.content_hash != context["content_hash"]
                or doc.active_revision != context["source_revision"]
            ):
                job.state, job.error_code, job.lease_token = "failed", "embedding_source_changed", None
                return {"job": None}
        return {
            "job": {
                **fields(job, "id", "lease_token", "lease_until"),
                "document_id": doc.id,
                "library_id": library.id,
                "directory": library.directory,
                "source_path": doc.source_path,
                "content_hash": doc.content_hash,
                "source_id": library.source_id,
                "proxied": bool(binding.connection_id or binding.namespace),
                "embedding": target,
            }
        }


class Lease(Input):
    job_id: str
    lease_token: str


class EmbeddingItem(Input):
    # Indentation belongs to code excerpts and is part of the versioned model input.
    model_config = ConfigDict(str_strip_whitespace=False)
    text: str = Field(default="", max_length=2000)
    image: str | None = Field(default=None, max_length=4 * 1024 * 1024, repr=False)


class Embed(Lease):
    request_id: str | None = Field(default=None, min_length=36, max_length=36)
    items: list[EmbeddingItem] = Field(min_length=1, max_length=4)


@router.post("/jobs/embed")
def embed_job(data: Embed, request: Request):
    from .embedding_images import validate_image

    worker_auth(request)
    with transaction() as db:
        job = owned_job(db, data)
        target = embedding.job_context(db, job)["target"]
        if not target.get("index_enabled", True):
            raise Problem("retrieval_disabled", "仅阅读文档不调用检索模型", 409)
        if target["supports_images"] and len(data.items) > 1:
            raise Problem("embedding_batch_limit", "图文模型每次仅处理一个片段", 422)
        items = []
        for item in data.items:
            if item.image:
                validate_image(item.image)
            elif not item.text.strip():
                raise Problem("invalid_input", "片段内容不能为空", 422)
            check_secret(item.text)
            items.append(item.model_dump(exclude_none=True))
        owner_id = db.scalar(select(Library.owner_id).join(Document).where(Document.id == job.document_id))
        from .membership import active_account
        active_account(db, owner_id)
        import hashlib
        request_id = data.request_id or hashlib.sha256(str(items).encode()).hexdigest()[:32]
        reference = f"embedding-job:{job.id}:{data.lease_token}:{request_id}"
        result = embedding_provider.embed(target, items, owner_id=owner_id, reference=reference)
        job.embedding_usage = embedding.merge_usage(job.embedding_usage, result["usage"])
        return result


def owned_job(db, data):
    binding = fence(db)
    embedding.fence(db)
    if binding.migration_id:
        raise Problem("stale_job", "原件迁移已暂停导入", 409)
    library_id = db.scalar(select(Document.library_id).join(Job).where(Job.id == data.job_id))
    if library_id:
        db.scalar(select(Library).where(Library.id == library_id).with_for_update())
    job = db.scalar(select(Job).where(Job.id == data.job_id).with_for_update())
    if not job or job.state != "running" or job.lease_token != data.lease_token or job.lease_until < now():
        raise Problem("stale_job", "导入租约已失效", 409)
    embedding.job_context(db, job)
    return job


@router.post("/maintenance")
def maintenance(request: Request):
    from .document_trash import process_purge

    worker_auth(request)
    process_purge()
    return {"ok": True}


@router.post("/jobs/renew")
def renew(data: Lease, request: Request):
    worker_auth(request)
    with transaction() as db:
        job = owned_job(db, data)
        job.lease_until = now() + timedelta(minutes=5)
    return {"ok": True}


class PublishedChunk(Input):
    model_config = ConfigDict(str_strip_whitespace=False)
    id: str = Field(min_length=36, max_length=36)
    text: str = Field(min_length=1, max_length=2000)
    location: dict


class Publish(Lease):
    content_hash: str
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    model_revision: str
    chunks: list[PublishedChunk] = Field(min_length=1, max_length=20000)


@router.post("/jobs/publish")
def publish(data: Publish, request: Request):
    worker_auth(request)
    with transaction() as db:
        job = owned_job(db, data)
        doc = db.scalar(select(Document).where(Document.id == job.document_id).with_for_update())
        if doc.deleted_at or doc.content_hash != data.content_hash:
            raise Problem("source_changed", "原件已经变化", 409)
        target = embedding.job_context(db, job)["target"]
        expected_revision = embedding.revision_for(data.content_hash, target)
        if data.revision != expected_revision or data.model_revision != target["revision"]:
            raise Problem("model_mismatch", "版本包与配置不一致", 409)
        for position, chunk in enumerate(data.chunks):
            if not chunk.text.strip():
                raise Problem("invalid_chunk", "片段内容不能为空", 422)
            check_secret(chunk.text)
            if chunk.id != embedding.chunk_id(doc.id, data.revision, position):
                raise Problem("invalid_chunk", "片段标识与版本不匹配", 409)
        existing = db.scalar(
            select(Revision).where(Revision.document_id == doc.id, Revision.revision == data.revision)
        )
        raw = None
        if not existing:
            library = db.get(Library, doc.library_id)
            raw = read_original(db, library, doc.source_path, checksum=data.content_hash)
            if job.embedding_migration_id:
                read_original(db, library, doc.source_path, checksum=data.content_hash, revision=True)
            else:
                archive(db, library, raw, data.content_hash)
            db.add(
                Revision(
                    document_id=doc.id,
                    revision=data.revision,
                    content_hash=data.content_hash,
                    parser_version=target["parser_version"],
                    model_revision=data.model_revision,
                    chunk_count=len(data.chunks),
                )
            )
            for i, chunk in enumerate(data.chunks):
                db.add(
                    Chunk(
                        id=chunk.id,
                        document_id=doc.id,
                        revision=data.revision,
                        position=i,
                        text=chunk.text,
                        location=chunk.location,
                    )
                )
        else:
            saved = list(
                db.scalars(
                    select(Chunk)
                    .where(Chunk.document_id == doc.id, Chunk.revision == data.revision)
                    .order_by(Chunk.position)
                )
            )
            if len(saved) != len(data.chunks) or any(
                (a.id, a.text, a.location) != (b.id, b.text, b.location)
                for a, b in zip(saved, data.chunks, strict=True)
            ):
                raise Problem(
                    "embedding_parse_changed", "同一版本的解析结果发生变化，请新建模型配置后重建", 409
                )
        if not job.embedding_migration_id:
            from .document_versions import scan_publication
            scan_publication(db, doc, raw)
            doc.active_revision, doc.status, doc.error_code, doc.updated_at = (
                data.revision,
                "ready",
                None,
                now(),
            )
        job.state, job.lease_token = "done", None
    return {"ok": True}


class Failure(Lease):
    code: str = Field(pattern="^[a-z_]{1,80}$")


@router.post("/jobs/fail")
def fail(data: Failure, request: Request):
    worker_auth(request)
    with transaction() as db:
        job = owned_job(db, data)
        doc = db.get(Document, job.document_id)
        job.state, job.error_code, job.lease_token = "failed", data.code, None
        if not job.embedding_migration_id:
            doc.status, doc.error_code = (
                ("quarantined" if data.code == "quarantined_sensitive" else "failed"),
                data.code,
            )
    return {"ok": True}


@router.post("/jobs/original")
def job_original(data: Lease, request: Request):
    from fastapi.responses import Response

    worker_auth(request)
    with transaction() as db:
        job = owned_job(db, data)
        doc = db.get(Document, job.document_id)
        if doc.deleted_at:
            raise Problem("stale_job", "导入任务已失效", 409)
        raw = read_original(db, db.get(Library, doc.library_id), doc.source_path, checksum=doc.content_hash)
        return Response(raw, media_type="application/octet-stream")


@router.post("/libraries/{library_id}/scan")
def scan_stored(library_id: str, request: Request):
    from .object_store import sha
    from .storage import check_library

    worker_auth(request)
    with transaction() as db:
        binding = fence(db)
        if binding.migration_id or embedding.fence(db).migration_id:
            return {"ok": True, "paused": True}
        library = db.scalar(select(Library).where(Library.id == library_id).with_for_update())
        if not library:
            raise Problem("not_found", "资料库不存在", 404)
        data = Scan(
            scan_id=uid(),
            library_id=library.id,
            source_id=library.source_id,
            scan_generation=library.scan_generation,
            storage_version=binding.version,
            healthy=False,
        )
        try:
            store = current(db)
            check_library(store, library)
            for key, size in store.list(library.directory + "/").items():
                relative = key.removeprefix(library.directory + "/")
                try:
                    relative = safe_relative(relative)
                except Problem:
                    continue
                raw = store.read(key)
                if len(raw) != size:
                    raise Problem("source_changed", "原件在扫描期间变化", 409)
                data.files.append(ScanFile(path=relative, size=size, sha256=sha(raw)))
            check_library(store, library)
            data.healthy = True
        except Problem:
            data.files = []
        # Snapshot application uses a new transaction and rechecks generation;
        # publication between these steps invalidates the snapshot.
    return scan(data, request)
