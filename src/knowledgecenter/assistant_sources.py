"""Citations reference evidence actually returned by an authorized internal read."""

import copy
import hashlib
import json
import re

from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from . import document_policy
from .assistant_tools import RESULT_LIMIT
from .common import Actor, Problem, fields
from .document_versions import latest
from .knowledge import document_get
from .models import AssistantRun, AssistantSource, Chunk, DocumentVersion, Library, Revision, now, uid
from .retrieval import version_state

MARKER = re.compile(r"\[\[source:([a-f0-9-]{36})\]\]")
READS = {"kb_read_blocks", "kb_search", "kb_read_document", "kb_read_chunk", "kb_read_article"}


def reference_actor(owner_id, scope=None):
    return Actor(owner_id, "assistant-source", kind="assistant", scopes={"kb:read": ["*"], "kb:structure": ["*"]}, document_scope=scope)


def article_text(article):
    from .document_versions import comparison_content
    return "\n".join(comparison_content(article)[0])


def capture(db, run, name, result):
    if name not in READS or not isinstance(result, dict):
        return result
    result = copy.deepcopy(result)
    actor = reference_actor(run.owner_id, run.source_scope)
    count = db.scalar(select(func.count()).select_from(AssistantSource).where(AssistantSource.run_id == run.id))
    if count >= 64:
        raise Problem("source_limit", "本轮已记录 64 个来源片段，请开始下一轮读取", 409)
    items = [result] if name == "kb_read_article" else result.get("items", [])
    sources = []
    # Budget complete citations, including repeated paths and heading metadata. A string
    # preview would lose the next cursor and could cut a citation in the middle.
    if name != "kb_read_article":
        remaining = RESULT_LIMIT - len(json.dumps({**result, "items": []}, ensure_ascii=False)) - 256
    for index, item in enumerate(items):
        doc_id = item.get("document_id") or (item.get("id") if name == "kb_read_article" else None)
        if not doc_id or count >= 64:
            continue
        doc = document_get(db, actor, doc_id)
        if name == "kb_read_article":
            text = article_text(item)[:12000]
            item["body"], item["body_format"] = text, "text"
            item.update(version_state(doc, item.get("revision"), item["content_hash"]))
            item["body_notice"] = "供模型理解的文字，最长 12000 字符；format 是原文件格式。HTML 排版与内嵌图片没有完整传入，不可声称已无损保留，请在修改预览中明确核对。"
            # A publication and a parser revision have distinct identities.
            # In particular restoring identical bytes is a new publication.
            version = latest(db, doc.id) if not item.get("revision") else None
            version_id = version.id if version and version.content_hash == item["content_hash"] else None
            reference = {"kind": "article", "content_hash": item["content_hash"], "revision": item.get("revision"),
                "version_id": version_id, "lifecycle_version": doc.lifecycle_version,
                "location": {"section": "文章正文", "character_start": 0, "character_end": len(text)}, "length": len(text)}
        elif name == "kb_read_blocks":
            text = item["text"]
            if not text:
                continue
            reference = {"kind": "block", "block_id": item["block_id"], "version_id": result["version_id"],
                "content_hash": result["content_hash"], "lifecycle_version": result["lifecycle_version"],
                "location": {"section": "段落 " + str(item["position"] + 1), "position": item["position"]},
                "length": len(text)}
        else:
            chunk = db.get(Chunk, item.get("chunk_id"))
            if not chunk or chunk.document_id != doc.id or chunk.revision != item.get("revision"):
                continue
            text = str(item.get("text", ""))
            if not text or not chunk.text.startswith(text):
                continue
            revision = db.scalar(select(Revision).where(Revision.document_id == doc.id, Revision.revision == chunk.revision))
            # Search may have run before a newer original arrived. Refresh the effective state on capture.
            item.update(version_state(doc, chunk.revision, revision.content_hash if revision else None))
            reference = {"kind": "chunk", "chunk_id": chunk.id, "revision": chunk.revision,
                "content_hash": revision.content_hash if revision else None,
                "location": {**chunk.location, "chunk_position": chunk.position + 1}, "length": len(text)}
        reference.update(title=doc.title, text_hash=hashlib.sha256(text.encode()).hexdigest())
        row = AssistantSource(id=uid(), owner_id=run.owner_id, run_id=run.id, document_id=doc.id, reference=reference)
        item["source_id"], item["citation"] = row.id, f"[[source:{row.id}]]"
        if name != "kb_read_article":
            remaining -= len(json.dumps(item, ensure_ascii=False)) + 2
            if remaining < 0:
                if index == 0:
                    raise Problem("source_too_large", "单条证据超过助手工具预算，请缩小范围或查看原文", 422)
                result["items"] = items[:index]
                if name == "kb_read_blocks":
                    result["next_offset"] = result["offset"] + index
                elif name == "kb_read_document":
                    result["next_cursor"] = chunk.position
                    result["source_notice"] = "本页按完整证据截断，请用同一修订和 next_cursor 继续读取。"
                else:
                    result["source_notice"] = "证据超出工具预算，请缩小范围重新检索。"
                break
        db.add(row)
        sources.append(public_source(db, row, actor))
        count += 1
        if count == 64 and index + 1 < len(items):
            result["items"] = items[:index + 1]
            result["source_notice"] = "本轮引用已达上限，请开始下一轮读取。"
            if name == "kb_read_blocks":
                result["next_offset"] = result["offset"] + index + 1
            elif name == "kb_read_document":
                result["next_cursor"] = chunk.position + 1
            break
    if sources:
        from .assistant_runtime import emit
        emit(db, run, "sources", {"items": sources})
    return result


def capture_web(db, run, result):
    result = copy.deepcopy(result)
    count = db.scalar(select(func.count()).select_from(AssistantSource).where(AssistantSource.run_id == run.id))
    sources = []
    for item in result.get("items", []):
        if count >= 64:
            result["source_notice"] = "本轮引用片段已达上限，超出部分未生成引用标识。"
            break
        row = AssistantSource(id=uid(), owner_id=run.owner_id, run_id=run.id, document_id=None,
            reference={"kind": "web", "web_kind": item["kind"], "url": item["url"], "title": item["title"],
                "text": item["text"], "text_hash": hashlib.sha256(item["text"].encode()).hexdigest(),
                "truncated": item["truncated"], "location": {"section": "搜索摘要" if item["kind"] == "search" else "网页正文片段"}}, created_at=now())
        db.add(row)
        item.update(source_id=row.id, citation=f"[[source:{row.id}]]", recorded_at=row.created_at.isoformat())
        sources.append(public_source(db, row, reference_actor(run.owner_id)))
        count += 1
    if sources:
        from .assistant_runtime import emit
        emit(db, run, "sources", {"items": sources})
    return result


def ancestry(db, run):
    from .assistant_scope import normalized
    rows = list(db.scalars(select(AssistantRun).options(load_only(AssistantRun.id, AssistantRun.source_scope, AssistantRun.created_at)).where(AssistantRun.conversation_id == run.conversation_id,
        AssistantRun.created_at <= run.created_at).order_by(AssistantRun.created_at.desc(), AssistantRun.id.desc()).limit(2001)))
    accepted = {run.id}
    for item in rows:
        if normalized(item.source_scope) != normalized(run.source_scope):
            break
        accepted.add(item.id)
    return accepted


def require_sources(db, run, ids):
    unique = list(dict.fromkeys(ids))
    if len(unique) > 32:
        raise Problem("source_limit", "每份成果最多关联 32 个来源", 422)
    rows = list(db.scalars(select(AssistantSource).where(AssistantSource.owner_id == run.owner_id, AssistantSource.id.in_(unique))))
    allowed = ancestry(db, run)
    if len(rows) != len(unique) or any(row.run_id not in allowed for row in rows):
        raise Problem("unverified_source", "引用并非本段对话实际读取的资料，请重新读取后生成", 409)
    for row in rows:
        if row.reference.get("kind") == "web":
            from .assistant_scope import restricted
            if restricted(run.source_scope):
                raise Problem("unverified_source", "指定资料模式不能引用外部网页", 409)
        else:
            document_get(db, reference_actor(run.owner_id, run.source_scope), row.document_id)
    return rows


def publication_id(ref):
    # Legacy sources with no exact publication keep the original digest or
    # parser revision. Never guess an event by picking the newest matching hash.
    if ref.get("version_id"):
        return ref["version_id"]
    return "parsed:" + ref["revision"] if ref.get("revision") else None


def public_source(db, row, actor, publications=None):
    if row.reference.get("kind") == "web":
        if row.owner_id != actor.user_id:
            return {"id": row.id, "available": False, "title": "来源已不可访问"}
        ref = row.reference
        return {"id": row.id, "kind": "web", "available": True, "title": ref["title"], "url": ref["url"],
            "content_hash": ref["text_hash"], "location": ref["location"], "web_kind": ref["web_kind"],
            "truncated": ref["truncated"], "recorded_at": row.created_at.isoformat() if row.created_at else None}
    try:
        doc = document_get(db, actor, row.document_id)
    except Problem:
        return {"id": row.id, "available": False, "title": "来源已不可访问"}
    ref = row.reference
    state = version_state(doc, ref.get("revision"), ref.get("content_hash"))
    if ref.get("version_id") and doc.lifecycle_version != ref.get("lifecycle_version"):
        if publications is None:
            publications = {}
        if doc.id not in publications:
            event = latest(db, doc.id)
            publications[doc.id] = event.id if event else None
        if publications[doc.id] != ref["version_id"]:
            state["historical"] = True
    return {"id": row.id, "document_id": doc.id, "title": ref["title"], "available": True,
        "revision": ref.get("revision"), "content_hash": ref.get("content_hash"), "location": ref["location"],
        "block_id": ref.get("block_id"), "version_id": publication_id(ref),
        "chunk_id": ref.get("chunk_id"), **state,
        "recorded_at": row.created_at.isoformat() if row.created_at else None}


def for_run(db, run):
    ids = set(MARKER.findall("\n".join(str(block.get("text", "")) for block in run.blocks)))
    rows = list(db.scalars(select(AssistantSource).where(AssistantSource.owner_id == run.owner_id,
        (AssistantSource.run_id == run.id) | AssistantSource.id.in_(ids)).order_by(AssistantSource.created_at).limit(256)))
    if not rows:
        return []
    allowed = ancestry(db, run)
    actor = reference_actor(run.owner_id, run.source_scope)
    publications = {}
    return [public_source(db, row, actor, publications) for row in rows if row.run_id in allowed]


def read_source(db, actor, source_id):
    document_policy.human_only(actor)
    document_policy.fence(db)
    row = db.get(AssistantSource, source_id)
    if not row or row.owner_id != actor.user_id:
        raise Problem("not_found", "来源不存在", 404)
    read_actor = reference_actor(actor.user_id)
    if row.reference.get("kind") == "web":
        ref = row.reference
        if hashlib.sha256(ref["text"].encode()).hexdigest() != ref["text_hash"]:
            raise Problem("source_changed", "网页片段校验未通过", 409)
        return {**public_source(db, row, read_actor), "text": ref["text"],
            "context": [{"text": ref["text"], "location": ref["location"], "selected": True}]}
    doc = document_get(db, read_actor, row.document_id)
    ref = row.reference
    if ref["kind"] == "chunk":
        chunk = db.get(Chunk, ref["chunk_id"])
        if not chunk or chunk.document_id != doc.id or chunk.revision != ref["revision"]:
            raise Problem("source_unavailable", "引用的历史片段已不可用", 404)
        text = chunk.text[:ref["length"]]
        neighbors = list(db.scalars(select(Chunk).where(Chunk.document_id == doc.id, Chunk.revision == chunk.revision,
            Chunk.position.between(chunk.position - 1, chunk.position + 1)).order_by(Chunk.position)))
        context = [{"text": item.text[:12000], "location": item.location, "selected": item.id == chunk.id} for item in neighbors]
    else:
        from pathlib import PurePosixPath

        from .article_content import ARTICLE_MAX_BYTES, unpack_article
        from .articles import EDITABLE
        from .parsers import decode
        from .storage import read_original
        raw = read_original(db, db.get(Library, doc.library_id), doc.source_path,
            checksum=ref["content_hash"], revision=True, missing=True, limit=ARTICLE_MAX_BYTES)
        if raw is None and doc.content_hash == ref["content_hash"]:
            raw = read_original(db, db.get(Library, doc.library_id), doc.source_path,
                checksum=ref["content_hash"], limit=ARTICLE_MAX_BYTES)
        if raw is None:
            raise Problem("source_unavailable", "引用的历史原件已不可用", 404)
        format = EDITABLE.get(PurePosixPath(doc.source_path).suffix.lower())
        article = unpack_article(raw, ref["title"]) if format == "html" else {"format": format, "body": decode(raw)}
        if ref["kind"] == "block":
            from .document_block_content import Parsed
            from .document_blocks import fold_map
            parsed = Parsed(article["body"], format)
            version_row = db.get(DocumentVersion, ref["version_id"]) if ref.get("version_id") else None
            if ref.get("version_id") and (
                not version_row or version_row.document_id != doc.id or version_row.content_hash != ref["content_hash"]
            ):
                raise Problem("source_changed", "原文版本不匹配", 409)
            if version_row:
                fold_map(doc.id, ref["content_hash"], parsed, version_row)
                block = next((b for b in parsed.blocks if b.id == ref["block_id"]), None)
            else:
                # An external file may have been selected before its first publication.
                # The verified original hash, position and excerpt digest fix that read.
                pos = ref["location"]["position"]
                block = parsed.blocks[pos] if 0 <= pos < len(parsed.blocks) else None
            if not block:
                raise Problem("source_unavailable", "此版本未找到引用的段落", 404)
            text = block.text[:ref["length"]]
        else:
            text = article_text(article)[:ref["length"]]
        context = [{"text": text, "location": ref["location"], "selected": True}]
    if hashlib.sha256(text.encode()).hexdigest() != ref["text_hash"]:
        raise Problem("source_changed", "来源校验未通过，不能作为已核对引用显示", 409)
    return {**public_source(db, row, read_actor), "text": text, "context": context,
        "document": fields(doc, "id", "library_id", "title", "content_hash", "lifecycle_version")}
