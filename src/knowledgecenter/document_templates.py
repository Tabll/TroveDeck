"""Space templates are explicit published snapshots. Using one creates a new private draft."""

import re
from uuid import UUID

from bs4 import BeautifulSoup
from pydantic import Field, model_validator
from sqlalchemy import func, select

from .actions import Input, Page, action
from .article_content import clean_html
from .article_drafts import DraftSave, save_draft
from .articles import ArticleRead, read_article
from .common import Problem, audit, fields
from .document_blocks import check_base
from .document_policy import human_only, machine_reader, scoped_documents
from .document_trash import LifecycleChange
from .knowledge import document_get, library_get
from .membership import active_account, entitlement, storage_totals
from .models import ArticleDraft, Document, Library, PageTemplate, TemplateUse, uid
from .parsers import check_secret

VARIABLE = re.compile(r"\{\{\s*([\w\u4e00-\u9fff][\w\u4e00-\u9fff .-]{0,31}?)\s*\}\}")
TEMPLATE_BYTES = 4 * 1024 * 1024


class SaveTemplate(LifecycleChange):
    name: str = Field(min_length=1, max_length=100)
    template_id: UUID | None = None
    template_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid(self):
        if bool(self.template_id) != bool(self.template_version) or any(ord(c) < 32 for c in self.name):
            raise ValueError("请提供单行名称，更新模板需同时指定模板与版本")
        return self


class TemplateKey(Input):
    template_id: UUID
    template_version: int = Field(ge=1)


class ArchiveTemplate(TemplateKey):
    archived: bool
    expected_archived: bool


class TemplateList(Page):
    library_id: UUID
    template_id: UUID | None = None
    archived: bool = False


class TemplateApply(TemplateKey):
    values: dict[str, str] = Field(default_factory=dict, max_length=20)


class TemplateDraft(TemplateApply):
    title: str = Field(min_length=1, max_length=300)
    parent_id: UUID | None = None
    search_enabled: bool = False


class TemplatePages(Page):
    template_id: UUID
    field: str = Field(default="", max_length=32)
    value: str = Field(default="", max_length=300)


def describe(row):
    return fields(row, "id", "version", "name", "library_id", "variables", "format", "created_at", "archived")


def variables(article):
    if article["format"] == "html":
        soup = BeautifulSoup(article["body"], "html.parser")
        nodes = list(soup.strings)
        if any(VARIABLE.search(str(value)) for tag in soup.find_all(True) for value in tag.attrs.values()):
            raise Problem("template_variable", "模板变量只能放在正文中，不能放在属性或地址中", 422)
        if len(VARIABLE.findall(soup.get_text())) != sum(len(VARIABLE.findall(node)) for node in nodes):
            raise Problem("template_variable", "变量被格式拆开，请统一变量的文字格式", 422)
    else:
        nodes = [article["body"]]
        if article["format"] == "markdown":
            # Markdown link targets can extend over more than one line.
            # Fail closed on a variable in a destination, raw HTML or a
            # reference definition. Escaping alone cannot fix its semantics.
            depth = 0
            definition = False
            for line in article["body"].splitlines():
                definition = bool(re.match(r"^ {0,3}\[[^]]+\]:", line)) or (definition and bool(line.strip()))
                for token in re.finditer(r"\]\s*\(|[()]|\{\{", line):
                    part = token[0]
                    if part.startswith("]") or (part == "(" and depth):
                        depth += 1
                    elif part == ")" and depth:
                        depth -= 1
                    elif (
                        part == "{{"
                        and (depth or definition or "<" in line)
                        and VARIABLE.match(line, token.start())
                    ):
                        raise Problem(
                            "template_variable", "模板变量只能放在正文中，不能放在属性或地址中", 422
                        )
    keys = list(dict.fromkeys(key for node in nodes for key in VARIABLE.findall(node)))
    if any(key in {"__proto__", "prototype", "constructor"} or key.startswith("__v_") for key in keys):
        raise Problem("template_variable", "请更换保留的模板变量名称", 422)
    if len(keys) > 20:
        raise Problem("template_variable", "一份模板最多包含 20 个不同的变量", 422)
    if sum(len(VARIABLE.findall(node)) for node in nodes) > 500:
        raise Problem("template_variable", "变量重复次数过多，请拆分模板", 422)
    return keys


def render(row, values):
    if set(values) != set(row.variables) or any(
        not v.strip()
        or len(v) > 300
        or len(v.splitlines()) != 1
        or any(ord(c) < 32 or c in "\u0085\u2028\u2029" for c in v)
        for v in values.values()
    ):
        raise Problem("template_values", "请完整填写模板变量，每项最多 300 个字符且不能换行", 422)

    def sub(match):
        value = values[match[1]]
        if row.format == "markdown":
            return re.sub(r"([\\\x60*_\[\]()<>!#|~&.+\-:@/=?])", r"\\\1", value)
        return value

    if row.format != "html":
        result = VARIABLE.sub(sub, row.body)
        if "/app/knowledge?" in result:
            from .document_block_content import text_rows

            def destinations(body):
                return [
                    link for b in text_rows(body.splitlines(), row.format == "markdown") for link in b.links
                ]

            if destinations(result) != destinations(row.body):
                raise Problem("template_variable", "填写的变量不能改变站内链接", 422)
        return result
    soup = BeautifulSoup(row.body, "html.parser")
    for node in list(soup.strings):
        if VARIABLE.search(node):
            node.replace_with(VARIABLE.sub(sub, node))
    return clean_html(soup.decode_contents())


def current_template(db, actor, template_id, *, write=False):
    query = (
        select(PageTemplate)
        .join(Library)
        .where(PageTemplate.id == str(template_id), Library.owner_id == actor.user_id)
        .order_by(PageTemplate.version.desc())
        .limit(1)
    )
    row = db.scalar(query)
    if not row:
        raise Problem("not_found", "未找到空间模板", 404)
    library_get(db, actor, row.library_id, "kb:write" if write else "kb:read")
    if write:
        db.get(Library, row.library_id, with_for_update=True)
        row = db.scalar(query.execution_options(populate_existing=True))
        if not row:
            raise Problem("not_found", "未找到空间模板", 404)
    return row


def check_version(row, version):
    if row.version != version:
        raise Problem("template_conflict", "模板已有新版本，请刷新后核对", 409)


@action("kb_save_template", SaveTemplate, "kb:write", write=True, mcp=False)
def save_template(db, actor, data):
    human_only(actor)
    doc = document_get(db, actor, data.document_id, "kb:write")
    db.get(Library, doc.library_id, with_for_update=True)
    db.refresh(doc, with_for_update=True)
    if doc.deleted_at:
        raise Problem("not_found", "文档已移除", 404)
    check_base(doc, data)
    if data.template_id:
        previous = current_template(db, actor, data.template_id)
        check_version(previous, data.template_version)
        if previous.library_id != doc.library_id or previous.archived:
            raise Problem("template_conflict", "请在同一空间选择可用模板", 409)
    article = read_article(db, actor, ArticleRead(document_id=doc.id))
    size = len(article["body"].encode()) + len(data.name.encode())
    if size > TEMPLATE_BYTES:
        raise Problem("template_size", "模板含图片最多 4 MiB", 413)
    user = active_account(db, actor.user_id, lock=True)
    limit = entitlement(db, user)["limits"]["storage_bytes"]
    if limit is not None and storage_totals(db, user.id)["bytes"] + size > limit:
        raise Problem("storage_quota", "文档空间不足，无法保留模板版本", 409)
    row = PageTemplate(
        id=str(data.template_id or uid()),
        version=(data.template_version or 0) + 1,
        library_id=doc.library_id,
        name=data.name,
        format=article["format"],
        variables=variables(article),
        body=article["body"],
        byte_size=size,
        document_id=doc.id,
        content_hash=doc.content_hash,
    )
    db.add(row)
    db.flush()
    audit(db, actor, "kb.template_saved", row.id, version=row.version, document_id=doc.id)
    return describe(row)


@action("kb_archive_template", ArchiveTemplate, "kb:write", write=True, mcp=False)
def archive_template(db, actor, data):
    human_only(actor)
    row = current_template(db, actor, data.template_id, write=True)
    check_version(row, data.template_version)
    if row.archived != data.expected_archived:
        raise Problem("template_conflict", "模板状态已变化，请刷新", 409)
    row.archived = data.archived
    audit(db, actor, "kb.template_archived", row.id, archived=row.archived, version=row.version)
    return describe(row)


def latest_query():
    last = (
        select(PageTemplate.id, func.max(PageTemplate.version).label("version"))
        .group_by(PageTemplate.id)
        .subquery()
    )
    return select(PageTemplate).join(
        last, (last.c.id == PageTemplate.id) & (last.c.version == PageTemplate.version)
    )


@action(
    "kb_list_templates",
    TemplateList,
    "kb:structure",
    description="列出指定空间可用的模板名称、版本和所需变量。不返回正文和实例数据。",
)
def list_templates(db, actor, data):
    library = library_get(db, actor, str(data.library_id))
    actor.check("kb:structure", library.id)
    machine = machine_reader(actor)
    if machine and (data.archived or data.template_id):
        raise Problem("forbidden", "仅本人可查阅模板历史", 403)
    query = latest_query().where(PageTemplate.archived == data.archived)
    if data.template_id:
        query = select(PageTemplate).where(PageTemplate.id == str(data.template_id))
    query = query.where(PageTemplate.library_id == library.id)
    if machine:
        query = query.join(Document, PageTemplate.document_id == Document.id).where(
            Document.library_id == library.id,
            Document.search_enabled.is_(True),
            Document.deleted_at.is_(None),
            Document.status != "quarantined",
            Document.content_hash == PageTemplate.content_hash,
            scoped_documents(actor),
        )
    rows = db.scalars(
        query.order_by(PageTemplate.created_at.desc(), PageTemplate.id)
        .offset(data.offset)
        .limit(data.limit + 1)
    ).all()
    items = []
    for row in rows[: data.limit]:
        if machine:
            check_secret(row.name)
            for variable in row.variables:
                check_secret(variable)
        items.append({**describe(row), "document_id": row.document_id})
    return {"items": items, "has_more": len(rows) > data.limit}


def applicable(db, actor, data, *, write=False):
    row = current_template(db, actor, data.template_id, write=write)
    check_version(row, data.template_version)
    if row.archived:
        raise Problem("template_archived", "模板已归档，请先恢复", 409)
    if machine_reader(actor):
        actor.check("kb:structure", row.library_id)
        doc = document_get(db, actor, row.document_id)
        if doc.content_hash != row.content_hash or doc.library_id != row.library_id:
            raise Problem("not_found", "模板原文已变化，不能提供给 AI", 404)
        article = read_article(db, actor, ArticleRead(document_id=doc.id))
        if article["body"] != row.body:
            raise Problem("not_found", "模板原文已变化", 404)
        check_secret(row.name)
    return row


@action(
    "kb_preview_template",
    TemplateApply,
    "kb:structure",
    description="按变量预览可访问的当前空间模板，返回纯文字供核对，不保存草稿或创建文档。",
)
def preview_template(db, actor, data):
    row = applicable(db, actor, data)
    body = render(row, data.values)
    text = BeautifulSoup(body, "html.parser").get_text("\n") if row.format == "html" else body
    if machine_reader(actor):
        check_secret(text)
    return {
        **describe(row),
        "document_id": row.document_id,
        "text": text[:12000],
        "truncated": len(text) > 12000,
    }


@action("kb_use_template", TemplateDraft, "kb:write", write=True, mcp=False)
def use_template(db, actor, data):
    human_only(actor)
    row = applicable(db, actor, data, write=True)
    if any(ord(c) < 32 for c in data.title):
        raise Problem("invalid_title", "标题请保持在一行")
    draft = save_draft(
        db,
        actor,
        DraftSave(
            draft_id=uid(),
            account_id=actor.user_id,
            expected_version=0,
            library_id=row.library_id,
            title=data.title,
            format=row.format,
            body=render(row, data.values),
            parent_id=str(data.parent_id) if data.parent_id else None,
            search_enabled=data.search_enabled,
        ),
    )
    db.add(TemplateUse(draft_id=draft["id"], template_id=row.id, version=row.version, properties=data.values))
    audit(db, actor, "kb.template_used", row.id, version=row.version, draft_id=draft["id"])
    return draft


@action("kb_template_pages", TemplatePages, "kb:read", mcp=False)
def template_pages(db, actor, data):
    human_only(actor)
    template = current_template(db, actor, data.template_id)
    query = (
        select(TemplateUse, Document)
        .join(ArticleDraft, TemplateUse.draft_id == ArticleDraft.id)
        .join(Document, Document.id == ArticleDraft.document_id)
        .where(
            TemplateUse.template_id == template.id,
            ArticleDraft.owner_id == actor.user_id,
            ArticleDraft.state == "published",
            Document.deleted_at.is_(None),
            Document.library_id == template.library_id,
        )
    )
    if data.field:
        query = query.where(TemplateUse.properties[data.field].astext == data.value)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(Document.updated_at.desc(), Document.id).offset(data.offset).limit(data.limit)
    )
    return {
        "items": [
            {
                "document_id": doc.id,
                "title": doc.title,
                "properties": item.properties,
                "version": item.version,
            }
            for item, doc in rows
        ],
        "total": total,
    }
