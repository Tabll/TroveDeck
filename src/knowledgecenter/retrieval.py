"""Permission-scoped search. PostgreSQL decides what is readable, including after vector recall."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field
from qdrant_client import models as qm
from sqlalchemy import and_, case, func, literal, select

from . import document_policy, embedding, embedding_provider, error_reporting
from .actions import Input
from .common import Problem, fields, scope_query
from .models import Chunk, Document, Library, Revision

FIRST_BATCH = 80
MAX_BATCH = 160
PER_DOCUMENT = 3


class Filters(Input):
    labels: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(
        default_factory=list, max_length=12, description="同时包含的标签"
    )
    formats: list[Annotated[str, Field(pattern="^[a-z0-9]{1,10}$")]] = Field(
        default_factory=list, max_length=20, description="文件后缀任选其一，如 html、md、pdf"
    )
    ancestor_id: str | None = Field(default=None, min_length=1, max_length=36, description="本页及获准子页")
    updated_since: AwareDatetime | None = Field(
        default=None, description="文档记录更新起点，带时区，非业务生效日期"
    )


class Search(Input):
    query: str = Field(min_length=1, max_length=1000)
    library_ids: list[str] | None = Field(default=None, max_length=100)
    top_k: int = Field(default=8, ge=1, le=20)
    intent: Literal["search", "exact"] = Field(
        default="search", description="exact 只按原词查找，不调用向量模型"
    )
    filters: Filters = Field(default_factory=Filters)


def apply_filters(query, filters, visible):
    if filters.ancestor_id:
        # Require a permitted root and an unbroken, visible path within the same library.
        tree = (
            select(Document.id, Document.library_id, literal(0).label("depth"))
            .where(*visible, Document.id == filters.ancestor_id)
            .cte("visible_tree", recursive=True)
        )
        tree = tree.union_all(
            select(Document.id, Document.library_id, tree.c.depth + 1)
            .join(tree, and_(Document.parent_id == tree.c.id, Document.library_id == tree.c.library_id))
            .where(*visible, tree.c.depth < 16)
        )
        query = query.where(Document.id.in_(select(tree.c.id)))
    if filters.labels:
        query = query.where(Document.labels.contains(filters.labels))
    if filters.formats:
        query = query.where(func.lower(func.split_part(Document.source_path, ".", -1)).in_(filters.formats))
    if filters.updated_since:
        query = query.where(Document.updated_at >= filters.updated_since)
    return query


def version_state(doc, revision, source_hash):
    freshness = "unknown" if not source_hash else ("current" if source_hash == doc.content_hash else "stale")
    return {
        "source_hash": source_hash,
        "freshness": freshness,
        "is_active_revision": revision == doc.active_revision if revision else None,
        "historical": freshness == "stale" or bool(revision and revision != doc.active_revision),
        "status": doc.status,
    }


def evidence(chunk, doc, revision):
    return {
        "library_id": doc.library_id,
        "document_id": doc.id,
        "revision": chunk.revision,
        "chunk_id": chunk.id,
        "title": doc.title,
        "source_path": doc.source_path,
        "location": {**chunk.location, "chunk_position": chunk.position + 1},
        "text": chunk.text,
        "indexed_at": revision.created_at.isoformat() if revision else None,
        **version_state(doc, chunk.revision, revision.content_hash if revision else None),
    }


def coverage(db, eligible):
    active = Document.active_revision.is_not(None)
    known = Revision.content_hash.is_not(None)
    return dict(
        db.execute(
            select(
                func.count().label("total"),
                func.count().filter(active).label("indexed"),
                func.count()
                .filter(active, known, Revision.content_hash == Document.content_hash)
                .label("current"),
                func.count()
                .filter(active, known, Revision.content_hash != Document.content_hash)
                .label("stale"),
                func.count().filter(active, ~known).label("unknown"),
                func.count().filter(Document.status.in_(("failed", "quarantined"))).label("failed"),
            )
            .select_from(Document)
            .outerjoin(
                Revision,
                and_(Revision.document_id == Document.id, Revision.revision == Document.active_revision),
            )
            .where(Document.id.in_(eligible))
        )
        .mappings()
        .one()
    )


def point_filter(db, allowed, eligible, restrictive):
    must = [qm.FieldCondition(key="library_id", match=qm.MatchAny(any=allowed))]
    if restrictive:
        ids = list(db.scalars(eligible.where(Document.active_revision.is_not(None))))
        if not ids:
            return None
        must.append(qm.FieldCondition(key="document_id", match=qm.MatchAny(any=ids)))
        return qm.Filter(must=must)
    # For a whole library avoid sending every live document ID on each keystroke.
    excluded = list(
        db.scalars(
            select(Document.id).where(
                Document.library_id.in_(allowed),
                Document.deleted_at.is_not(None)
                | Document.search_enabled.is_(False)
                | Document.active_revision.is_(None),
            )
        )
    )
    denied = [qm.FieldCondition(key="document_id", match=qm.MatchAny(any=excluded))] if excluded else None
    return qm.Filter(must=must, must_not=denied)


def vector_ids(client, target, vector, filters, limit):
    options = {
        "collection_name": target["collection"],
        "query_filter": filters,
        "limit": limit,
        "with_payload": False,
    }
    if target["sparse"]:
        hits = client.query_points(
            **options,
            prefetch=[
                qm.Prefetch(query=vector["dense"], using="dense", limit=limit, filter=filters),
                qm.Prefetch(
                    query=qm.SparseVector(**vector["sparse"]), using="sparse", limit=limit, filter=filters
                ),
            ],
            query=qm.FusionQuery(fusion=qm.Fusion.RRF),
        )
    else:
        hits = client.query_points(**options, query=vector["dense"], using="dense")
    return [str(hit.id) for hit in hits.points]


def literal_ids(db, query, eligible):
    # Rank within each document before limiting, so a long manual cannot consume the whole text budget.
    slot = func.row_number().over(
        partition_by=Chunk.document_id,
        order_by=(
            case((Chunk.location["kind"].as_string() == "heading", 1), else_=0),
            Chunk.position,
        ),
    )
    matches = (
        select(Chunk.id, Chunk.document_id, slot.label("slot"), Document.title)
        .join(Document, Chunk.document_id == Document.id)
        .where(
            Document.id.in_(eligible),
            Chunk.revision == Document.active_revision,
            Chunk.text.icontains(query, autoescape=True),
        )
    ).subquery()
    ranked = db.execute(
        select(matches.c.id, matches.c.slot)
        .where(matches.c.slot <= PER_DOCUMENT + 1)
        .order_by(
            matches.c.slot,
            (func.lower(matches.c.title) == query.lower()).desc(),
            matches.c.title,
            matches.c.document_id,
        )
        .limit(FIRST_BATCH + 1)
    ).all()
    # One extra slot detects omitted matches without a separate whole-corpus count query.
    ids = [row.id for row in ranked[:FIRST_BATCH] if row.slot <= PER_DOCUMENT]
    return ids, len(ids) < len(ranked)


def verified(db, eligible, ids):
    if not ids:
        return {}
    rows = db.execute(
        select(Chunk, Document, Revision)
        .join_from(Chunk, Document, Chunk.document_id == Document.id)
        .outerjoin(Revision, and_(Revision.document_id == Document.id, Revision.revision == Chunk.revision))
        .where(Chunk.id.in_(ids), Document.id.in_(eligible), Chunk.revision == Document.active_revision)
        .execution_options(populate_existing=True)
    )
    return {chunk.id: (chunk, doc, revision) for chunk, doc, revision in rows}


def ranked_items(data, exact, vectors, rows):
    # Combine ranks, not model scores. A title may boost a document, never supply a chunk.
    text_rank = {key: i for i, key in enumerate(exact)}
    vector_rank = {key: i for i, key in enumerate(vectors)}
    query = data.query.casefold()
    ranking = []
    for key, (chunk, doc, _) in rows.items():
        title = doc.title.casefold()
        score, reasons = 0.0, []
        if key in text_rank:
            score += 1 / (8 + text_rank[key])
            reasons.append("text")
        if key in vector_rank:
            score += 1 / (12 + vector_rank[key])
            reasons.append("vector")
        if query in title:
            score += 0.10 if query == title else 0.025
            reasons.append("title")
        # A semantic hit on a standalone heading is a locator, not the section's actual answer.
        # Let exact heading queries through, and keep navigation hits as last-resort context.
        location = chunk.location
        header_only = location.get("kind") == "heading" or (
            location.get("kind") == "table" and location.get("row") == location.get("header_row") == 1
        )
        ranking.append((header_only and key not in text_rank, -score, doc.id, chunk.position, key, reasons))
    results, counts = [], {}
    for _, _, doc_id, _, key, reasons in sorted(ranking):
        if counts.get(doc_id, 0) >= PER_DOCUMENT:
            continue
        counts[doc_id] = counts.get(doc_id, 0) + 1
        results.append({**evidence(*rows[key]), "match_reasons": reasons})
        if len(results) == data.top_k:
            break
    return results


def search_documents(db, actor, data, client_factory):
    libraries = scope_query(
        select(Library.id).where(Library.owner_id == actor.user_id), Library.id, actor, "kb:read"
    )
    if data.library_ids is not None:
        libraries = libraries.where(Library.id.in_(data.library_ids))
    document_scope = actor.document_scope or {}
    if document_scope.get("mode") == "libraries":
        libraries = libraries.where(Library.id.in_(document_scope.get("library_ids", [])))
    allowed = list(db.scalars(libraries))
    visible = (
        Document.library_id.in_(allowed),
        document_policy.scoped_documents(actor),
        Document.deleted_at.is_(None),
        Document.search_enabled.is_(True),
    )
    eligible = apply_filters(select(Document.id).where(*visible), data.filters, visible)
    binding = embedding.fence(db)
    target = binding.current
    scope = coverage(db, eligible)
    vector_mode = data.intent == "search"
    degraded = limited = False
    vector_matches = []
    if scope["indexed"] and vector_mode:
        condition = point_filter(
            db, allowed, eligible, document_scope.get("mode") == "documents" or data.filters != Filters()
        )
        if condition is not None:
            try:
                embedding.require_cloud(binding, target)
                vector = embedding_provider.embed(
                    target, [{"text": data.query}], "query", owner_id=actor.user_id
                )["vectors"][0]
                client = client_factory()
                vector_matches = vector_ids(client, target, vector, condition, FIRST_BATCH)
            except Exception as error:
                if isinstance(error, Problem) and error.code == "model_mismatch":
                    raise
                error_reporting.capture(error, "search")
                degraded = True
            if len(vector_matches) == FIRST_BATCH:
                # SQL failures must propagate. Do not put the transaction in an exception fallback.
                valid = verified(db, eligible, vector_matches)
                unique_docs = {doc.id for _, doc, _ in valid.values()}
                if len(unique_docs) < min(scope["indexed"], data.top_k) or len(valid) < data.top_k:
                    try:
                        more = vector_ids(client, target, vector, condition, MAX_BATCH)
                        vector_matches = list(dict.fromkeys(vector_matches + more))
                        limited = len(more) == MAX_BATCH
                    except Exception as error:
                        error_reporting.capture(error, "search")
                        limited = True
    exact, text_limit = literal_ids(db, data.query, eligible) if scope["indexed"] else ([], False)
    rows = verified(db, eligible, list(dict.fromkeys(exact + vector_matches)))
    items = ranked_items(data, exact, vector_matches, rows)
    titles = db.scalars(
        select(Document)
        .where(
            Document.id.in_(eligible),
            Document.title.icontains(data.query, autoescape=True),
            Document.id.not_in([item["document_id"] for item in items]),
        )
        .order_by((func.lower(Document.title) == data.query.lower()).desc(), Document.title, Document.id)
        .limit(data.top_k + 1)
        .execution_options(populate_existing=True)
    ).all()
    return {
        "items": items,
        "title_matches": [
            {
                "document_id": d.id,
                **fields(d, "library_id", "title", "status", "source_path", "updated_at", "active_revision"),
            }
            for d in titles[: data.top_k]
        ],
        "mode": "text-only"
        if degraded or not vector_mode
        else ("hybrid" if target["sparse"] else "semantic"),
        "degraded": degraded,
        "notice": "模型或索引暂不可用，当前仅返回精确文本匹配" if degraded else None,
        "coverage": scope,
        "candidate_limit_reached": limited
        or text_limit
        or len(titles) > data.top_k
        or len(exact) > data.top_k,
    }
