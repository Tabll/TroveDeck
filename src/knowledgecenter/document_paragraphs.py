"""Paragraph changes are evidence-bound suggestions, never direct writes to a page."""

from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import select

from .actions import Input, Page, action
from .article_drafts import DraftSave, save_draft
from .articles import ArticleBody, encode_article
from .assistant_artifacts import create, metadata, proposal_run
from .assistant_sources import reference_actor
from .common import Actor, Problem, digest
from .document_block_content import MAX_EDIT
from .document_blocks import authorized, check_base, focused_ids, read_current
from .document_policy import human_only
from .document_trash import LifecycleChange
from .knowledge import document_get
from .models import ArticleDraft, AssistantArtifact, AssistantSource, Client, now, uid
from .parsers import check_secret


class ParagraphChange(Input):
    block_id: UUID
    text_hash: str = Field(pattern="^[0-9a-f]{64}$")
    replacement: str = Field(min_length=1, max_length=MAX_EDIT)
    reason: str = Field(default="", max_length=300)


class ParagraphProposal(LifecycleChange):
    changes: list[ParagraphChange] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique(self):
        if len({c.block_id for c in self.changes}) != len(self.changes):
            raise ValueError("同一段落不能提出多次修改")
        return self


class ParagraphInbox(Page):
    document_id: UUID | None = None


def target(db, actor, data):
    doc = authorized(db, actor, data.document_id)
    check_base(doc, data)
    allowed = focused_ids(actor, doc)
    if allowed and any(str(change.block_id) not in allowed for change in data.changes):
        raise Problem("block_not_found", "修改目标包含未选定的段落", 404)
    if actor.kind == "ai":
        actor.check("kb:propose", doc.library_id)
    return doc


def check_client(db, actor_id, owner_id):
    client = db.get(Client, actor_id.removeprefix("client:"), populate_existing=True)
    if (
        not client
        or client.user_id != owner_id
        or client.revoked_at
        or client.expires_at <= now()
        or actor_id != "client:" + client.id
    ):
        raise Problem("client_revoked", "提交提案的客户端授权已失效", 403)
    return Actor(owner_id, actor_id, kind="ai", scopes=client.scopes)


def materialize(db, actor, data):
    doc = target(db, actor, data)
    article, parsed, version = read_current(db, actor, doc)
    by_id = {b.id: (i, b) for i, b in enumerate(parsed.blocks)}
    changes = []
    for change in data.changes:
        if str(change.block_id) not in by_id:
            raise Problem("block_not_found", "原段落已移除或无法定位", 404)
        pos, block = by_id[str(change.block_id)]
        if digest(block.text) != change.text_hash:
            raise Problem("paragraph_conflict", "原段落已变化，请重新核对", 409)
        if change.replacement == block.text:
            raise Problem("no_changes", "新旧内容相同，无需修改", 422)
        check_secret(change.replacement)
        check_secret(change.reason)
        changes.append({**change.model_dump(mode="json"), "before": block.text, "position": pos})
        parsed.replace(block, change.replacement)
    body = parsed.render(annotate=article["format"] == "html")
    encode_article(
        ArticleBody(
            title=article["title"], source_url=article["source_url"], body=body, format=article["format"]
        )
    )
    return doc, article, version, changes, body, [[b.id, b.signature] for b in parsed.blocks]


def provenance(db, run, doc, version, changes):
    sources = db.scalars(
        select(AssistantSource).where(
            AssistantSource.run_id == run.id,
            AssistantSource.owner_id == run.owner_id,
            AssistantSource.document_id == doc.id,
        )
    )
    by_block = {
        (ref["block_id"], ref["text_hash"]): source.id
        for source in sources
        if (ref := source.reference).get("kind") == "block"
        and ref.get("content_hash") == doc.content_hash
        and ref.get("lifecycle_version") == doc.lifecycle_version
        and ref.get("version_id") == (version.id if version else None)
    }
    refs = []
    for change in changes:
        source = by_block.get((change["block_id"], change["text_hash"]))
        if not source:
            raise Problem("unverified_source", "请先用 kb_read_blocks 读取本轮要修改的每段原文", 409)
        change["source_id"] = source
        refs.append(source)
    return refs


@action("assistant_propose_paragraphs", ParagraphProposal, "kb:structure", write=True, mcp=False)
def propose_paragraphs(db, actor, data):
    run = proposal_run(db, actor)
    return submit(db, actor, data, run)


@action(
    "kb_propose_paragraphs",
    ParagraphProposal,
    "kb:propose",
    write=True,
    description="仅提交段落修改建议。先用 kb_read_blocks 读取原文、text_hash、content_hash 和 lifecycle_version。本人选取后才另存私人草稿，不能发布。",
)
def external_proposal(db, actor, data):
    if actor.kind != "ai":
        raise Problem("client_required", "此工具仅供单独授权的 MCP 客户端使用", 403)
    check_client(db, actor.id, actor.user_id)
    return submit(db, actor, data, None)


def submit(db, actor, data, run):
    doc, article, version, changes, _, _ = materialize(db, actor, data)
    refs = provenance(db, run, doc, version, changes) if run else []
    payload = {
        **data.model_dump(mode="json"),
        "changes": changes,
        "library_id": doc.library_id,
        "format": article["format"],
        "version_id": version.id if version else None,
        "origin": "assistant" if run else "mcp",
        "client_id": actor.id if not run else None,
    }
    return create(db, run, "paragraphs", doc.title, payload, refs, proposer=actor)


@action("kb_paragraph_inbox", ParagraphInbox, "kb:read", mcp=False)
def paragraph_inbox(db, actor, data):
    human_only(actor)
    query = select(AssistantArtifact).where(
        AssistantArtifact.owner_id == actor.user_id,
        AssistantArtifact.kind == "paragraphs",
        AssistantArtifact.state == "proposed",
    )
    if data.document_id:
        doc = document_get(db, actor, str(data.document_id))
        query = query.where(AssistantArtifact.target_document_id == doc.id)
    rows = db.scalars(
        query.order_by(AssistantArtifact.created_at.desc(), AssistantArtifact.id)
        .offset(data.offset)
        .limit(data.limit + 1)
    ).all()
    return {
        "items": [
            {
                **metadata(row),
                "document_id": row.target_document_id,
                "origin": row.payload["origin"],
                "count": len(row.payload["changes"]),
            }
            for row in rows[: data.limit]
        ],
        "has_more": len(rows) > data.limit,
    }


def replay(db, row, selected):
    payload = row.payload
    if not selected or any(i < 0 or i >= len(payload["changes"]) for i in selected):
        raise Problem("artifact_selection", "请选择需要采纳的段落", 422)
    actor = (
        check_client(db, payload["client_id"], row.owner_id)
        if row.run_id is None
        else reference_actor(row.owner_id)
    )
    data = ParagraphProposal(
        document_id=payload["document_id"],
        expected_hash=payload["expected_hash"],
        expected_version=payload["expected_version"],
        changes=[
            {k: value for k, value in payload["changes"][i].items() if k in ParagraphChange.model_fields}
            for i in selected
        ],
    )
    result = materialize(db, actor, data)
    doc, _, version, changes, _, _ = result
    if (
        doc.id != row.target_document_id
        or (version.id if version else None) != payload["version_id"]
        or any(c["before"] != payload["changes"][i]["before"] for i, c in zip(selected, changes, strict=True))
    ):
        raise Problem("version_conflict", "当前版本与审阅版本不一致，请重新生成", 409)
    return result


def adopt(db, actor, row, decision):
    if row.kind != "paragraphs" or str(decision.library_id) != row.payload["library_id"]:
        raise Problem("artifact_target", "段落修改必须保存在原文所在资料库", 409)
    doc, article, _, _, body, plan = replay(db, row, decision.selected)
    row.byte_size = 0
    db.flush()
    draft = save_draft(
        db,
        actor,
        DraftSave(
            draft_id=uid(),
            account_id=actor.user_id,
            expected_version=0,
            library_id=doc.library_id,
            document_id=doc.id,
            title=article["title"],
            format=article["format"],
            body=body,
            source_url=article["source_url"],
            search_enabled=doc.search_enabled,
            base_hash=doc.content_hash,
            base_version=doc.lifecycle_version,
        ),
    )
    db.get(ArticleDraft, draft["id"]).block_plan = plan
    return {"draft_id": draft["id"], "library_id": doc.library_id, "document_id": doc.id}
