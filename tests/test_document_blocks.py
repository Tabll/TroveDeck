"""Paragraph identity across publications, scoped links and template instances."""

from uuid import uuid4

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select

from knowledgecenter.actions import invoke
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.document_block_content import Parsed, internal_link
from knowledgecenter.membership import storage_totals
from knowledgecenter.models import DocumentVersion


@pytest.fixture
def library(read):
    return read("kb_list_libraries")["items"][0]["id"]


def make(call, library, body="<h2>流程</h2><p>七天</p><p>说明</p>", **kw):
    return call(
        "kb_create_article", {"library_id": library, "title": uuid4().hex[:10], "body": body, **kw}
    ).json()


def base(doc):
    return {
        "document_id": doc["id"],
        "expected_hash": doc["content_hash"],
        "expected_version": doc["lifecycle_version"],
    }


def update(call, doc, body, **kw):
    return call("kb_update_article", {**base(doc), "title": doc["title"], "body": body, **kw}).json()


def blocks(read, doc, **kw):
    return read("kb_read_blocks", {"document_id": doc["id"], **kw})["items"]


def machine(user, library):
    return Actor(user, "client:test", kind="ai", scopes={"kb:read": ["*"], "kb:structure": [library]})


def test_publish_reorder_split_copy_rename_reject_foreign_hints_and_restore(call, read, library, client):
    doc = make(call, library)
    original = read("kb_read_blocks", base(doc))
    heading, days, note = [row["block_id"] for row in original["items"]]
    annotated = read("kb_read_article", {"document_id": doc["id"], "with_blocks": True})["body"]
    assert days in annotated
    assert "data-kc-block" not in read("kb_read_article", {"document_id": doc["id"]})["body"]
    assert (
        days.encode()
        not in client.get(f"/api/v1/documents/{doc['id']}/original", params={"current": True}).content
    )
    forged = str(uuid4())
    changed = update(
        call,
        doc,
        f'<p data-kc-block="{note}">注释</p><h2 data-kc-block="{heading}">须知</h2>'
        f'<p data-kc-block="{days}">十天</p><p data-kc-block="{days}">拆出</p>'
        f'<p data-kc-block="{forged}">粘贴</p>',
    )
    ids = [r["block_id"] for r in blocks(read, changed)]
    assert ids[:3] == [note, heading, days] and len(set(ids)) == 5 and forged not in ids
    assert blocks(read, changed, block_id=days)[0]["text"] == "十天"
    assert client.post("/api/v1/query/kb_read_blocks", json=base(doc)).status_code == 409
    clone = make(call, library, annotated)
    assert not {r["block_id"] for r in blocks(read, clone)}.intersection(ids)
    restored = call(
        "kb_restore_source_version",
        {**base(changed), "confirmed": True, "version_id": original["version_id"]},
    ).json()
    current = read("kb_read_blocks", base(restored))
    assert current["items"] == original["items"] and current["version_id"] != original["version_id"]


def test_legacy_identity_survives_first_annotated_edit_without_rewriting_original(call, read, library):
    doc = make(call, library)
    with transaction() as db:
        db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == doc["id"])).block_map = None
    old = blocks(read, doc)
    assert old == blocks(read, doc)
    source = read("kb_read_article", {"document_id": doc["id"], "with_blocks": True})
    doc = update(call, doc, source["body"].replace("七天", "十四天"))
    assert blocks(read, doc, block_id=old[1]["block_id"])[0]["text"] == "十四天"


@pytest.mark.parametrize("format", ["text", "markdown"])
def test_plain_untouched_move_and_ambiguous_replacement_do_not_misroute(format, call, read, library):
    doc = make(call, library, "A\n\nB\nC\nD", format=format)
    a, b, c, d = [v["block_id"] for v in blocks(read, doc)]
    changed = update(call, doc, "D\nA\nB\ne", format=format)
    assert [v["block_id"] for v in blocks(read, changed)][:3] == [d, a, b]
    assert c not in {v["block_id"] for v in blocks(read, changed)}
    again = update(call, changed, "D\nx\ny\ne", format=format)
    assert not {a, b}.intersection(v["block_id"] for v in blocks(read, again))


def test_internal_links_are_strict_and_fenced():
    page, anchor = str(uuid4()), str(uuid4())
    path = f"/app/knowledge?id={page}&block={anchor}"
    assert internal_link(path) == (page, anchor, False)
    for bad in [
        "//example.org" + path,
        path + "&trash=1",
        path + "#outside",
        path + "&block=" + anchor,
        path + "/bad",
    ]:
        assert internal_link(bad) is None
    parsed = Parsed(
        f"[ok]({path})\n~~~js\n[ignore]({path})\n~~~\n\U00000060[inline]({path})\U00000060", "markdown"
    )
    assert sum(len(row.links) for row in parsed.blocks) == 1


def test_backlinks_are_current_permissioned_and_live(call, read, library, user):
    doc = make(call, library)
    block = blocks(read, doc)[1]["block_id"]
    url = f"/app/knowledge?id={doc['id']}&block={block}&embed=1"
    source = make(
        call,
        library,
        f'<p><a href="{url}">引用</a></p><p><a href="/app/knowledge?id={doc["id"]}">全页</a></p>',
    )
    outgoing = {"document_id": source["id"]}
    incoming = {"document_id": doc["id"], "direction": "incoming", "block_id": block}
    (row,) = read("kb_document_links", incoming)["items"]
    assert row["document_id"] == source["id"] and row["embedded"] and row["excerpt"] == "引用"
    assert read("kb_document_links", {**outgoing, "limit": 1})["next_offset"] == 1
    assert read("kb_document_links", outgoing)["items"][0]["excerpt"] == "七天"
    article = read("kb_read_article", {"document_id": doc["id"], "with_blocks": True})
    doc = update(call, doc, article["body"].replace("七天", "七个工作日"))
    assert read("kb_document_links", outgoing)["items"][0]["excerpt"] == "七个工作日"
    assert "七个工作日" not in read("kb_read_article", outgoing)["body"]
    with transaction() as db:
        assert invoke(db, machine(user, library), "kb_document_links", incoming)["items"]
        restricted = machine(user, library)
        restricted.document_scope = {"mode": "documents", "document_ids": [source["id"]]}
        assert not invoke(db, restricted, "kb_document_links", outgoing)["items"]
    doc = call("kb_update_document", {**base(doc), "search_enabled": False}).json()
    with transaction() as db:
        assert invoke(db, machine(user, library), "kb_document_links", outgoing)["items"] == []
    assert read("kb_document_links", outgoing)["items"][0]["excerpt"] == "七个工作日"
    doc = update(call, doc, "<h2>流程</h2><p>说明</p>")
    assert read("kb_document_links", outgoing)["items"][0]["status"] == "missing_block"
    call("kb_trash_document", base(doc))
    broken = read("kb_document_links", outgoing)["items"]
    assert all(i["status"] == "unavailable" and "title" not in i and "document_id" not in i for i in broken)
    update(call, source, "<p>没有引用</p>")
    assert not read("kb_document_links", outgoing)["items"]


def test_links_never_expose_foreign_peers(call, read, library, user):
    foreign = create_user("synthetic-2", "synthetic-other-password")
    with transaction() as db:
        other = Actor(foreign, foreign)
        lib = invoke(db, other, "kb_list_libraries", {})["items"][0]["id"]
        doc = invoke(
            db,
            other,
            "kb_create_article",
            {"library_id": lib, "title": "foreign", "body": "<p>other</p>"},
            str(uuid4()),
        )
    local = make(call, library, f'<p><a href="/app/knowledge?id={doc["id"]}">test</a></p>')
    assert read("kb_document_links", {"document_id": local["id"]})["items"] == [
        {"status": "unavailable", "origin_block_id": blocks(read, local)[0]["block_id"], "embedded": False}
    ]
    with transaction() as db:
        assert not invoke(
            db, other, "kb_document_links", {"document_id": doc["id"], "direction": "incoming"}
        )["items"]
        for name in ["kb_read_blocks", "kb_document_links"]:
            with pytest.raises(Problem):
                invoke(db, machine(user, library), name, {"document_id": doc["id"]})


def test_templates_variables_versioning_rollup_and_history(call, read, library, user):
    doc = make(
        call, library, "<h2>{{项目}}</h2><p>负责人 {{ 负责人 }}</p><table><tr><td>{{项目}}</td></tr></table>"
    )
    first = call("kb_save_template", {**base(doc), "name": "周会"}).json()
    key = {"template_id": first["id"], "template_version": 1}
    assert first["variables"] == ["项目", "负责人"]
    with transaction() as db:
        assert storage_totals(db, user)["template_bytes"] > 0
        assert invoke(db, machine(user, library), "kb_list_templates", {"library_id": library})["items"]
    assert not read("kb_template_pages", {"template_id": first["id"]})["items"]
    request = {**key, "title": "本次周会", "values": {"项目": "<b>text</b>", "负责人": "小李"}}
    for invalid in [{}, {"项目": "", "负责人": "人"}, {"项目": "p", "负责人": "n", "多余": "o"}]:
        assert call("kb_use_template", {**request, "values": invalid}, ok=False).status_code == 422
    new = call("kb_use_template", request, key="one-instance").json()
    assert call("kb_use_template", request, key="one-instance").json()["id"] == new["id"]
    identity = {"draft_id": new["id"], "account_id": user}
    body = read("article_read_draft", identity)["body"]
    assert not BeautifulSoup(body, "html.parser").find("b") and body.count("&lt;b&gt;") == 2
    assert not read("kb_template_pages", {"template_id": first["id"]})["items"]
    page = call("kb_publish_draft", {**identity, "expected_version": 1}).json()["document"]
    pages = read("kb_template_pages", {"template_id": first["id"], "field": "负责人", "value": "小李"})
    assert pages["total"] == 1 and pages["items"][0]["document_id"] == page["id"]
    assert not read("kb_template_pages", {"template_id": first["id"], "field": "负责人", "value": "小王"})[
        "items"
    ]
    assert {v["block_id"] for v in blocks(read, doc)}.isdisjoint(v["block_id"] for v in blocks(read, page))
    updated = update(call, doc, "<p>新版本 {{姓名}}</p>")
    with transaction() as db:
        assert not invoke(db, machine(user, library), "kb_list_templates", {"library_id": library})["items"]
    assert read("kb_preview_template", {**key, "values": request["values"]})["text"].startswith("<b>text")
    second = call("kb_save_template", {**base(updated), **key, "name": "会议 v2"}).json()
    assert second["version"] == 2
    assert call("kb_use_template", request, ok=False).status_code == 409
    assert call("kb_save_template", {**base(updated), **key, "name": "会议 v2"}, ok=False).status_code == 409
    versions = read("kb_list_templates", {"library_id": library, "template_id": first["id"]})
    assert [v["version"] for v in versions["items"]] == [2, 1]
    key["template_version"] = 2
    call("kb_archive_template", {**key, "archived": True, "expected_archived": False})
    assert not read("kb_list_templates", {"library_id": library})["items"]
    assert (
        call("kb_use_template", {**key, "values": {"姓名": "小李"}, "title": "归档"}, ok=False).status_code
        == 409
    )
    call("kb_archive_template", {**key, "archived": False, "expected_archived": True})
    assert len(read("kb_list_templates", {"library_id": library})["items"]) == 1
    assert (
        read("kb_template_pages", {"template_id": first["id"]})["items"][0]["properties"] == request["values"]
    )


def test_verified_merge_and_alias_on_incoming_outgoing_and_restore(call, read, library):
    doc = make(call, library, "<p>上半句</p><p>下半句</p><p>末尾</p>")
    original = read("kb_read_blocks", base(doc))
    first, second, last = [b["block_id"] for b in original["items"]]
    href = f"/app/knowledge?id={doc['id']}&block={second}&embed=1"
    peer = make(call, library, f'<p><a href="{href}">看下半句</a></p>')
    merged = update(
        call, doc, f'<p data-kc-block="{first}">上半句下半句</p><p data-kc-block="{last}">末尾</p>'
    )
    (row,) = blocks(read, merged, block_id=second)
    assert row["text"] == "上半句下半句" and row["merged_from"] == second and row["block_id"] == first
    (out,) = read("kb_document_links", {"document_id": peer["id"]})["items"]
    assert out["merged_from"] == second and out["block_id"] == first and out["excerpt"] == row["text"]
    for anchor in [first, second]:
        (link,) = read(
            "kb_document_links", {"document_id": doc["id"], "direction": "incoming", "block_id": anchor}
        )["items"]
        assert link["document_id"] == peer["id"]
    restored = call(
        "kb_restore_source_version", {**base(merged), "confirmed": True, "version_id": original["version_id"]}
    ).json()
    assert blocks(read, restored, block_id=second)[0] == original["items"][1]
    unrelated = update(call, restored, f'<p data-kc-block="{first}">上半句另一个词</p><p>末尾</p>')
    assert read("kb_document_links", {"document_id": peer["id"]})["items"][0]["status"] == "missing_block"
    assert second not in {item["block_id"] for item in blocks(read, unrelated)}


def test_identical_paragraph_swap_retains_identity_by_publication_not_hash(call, read, library):
    doc = make(call, library, "<p>相同</p><p>相同</p>")
    original = read("kb_read_blocks", base(doc))
    first, second = [item["block_id"] for item in original["items"]]
    doc = update(call, doc, f'<p data-kc-block="{second}">相同</p><p data-kc-block="{first}">相同</p>')
    swapped = read("kb_read_blocks", base(doc))
    assert swapped["content_hash"] == original["content_hash"]
    assert swapped["version_id"] != original["version_id"]
    assert [b["block_id"] for b in swapped["items"]] == [second, first]
    doc = update(call, doc, f'<p data-kc-block="{first}">保持</p><p>相同</p>')
    assert second not in [x["block_id"] for x in blocks(read, doc)]


def test_paste_before_an_exact_original_cannot_steal_its_identity(call, read, library):
    doc = make(call, library, "<p>唯一</p><p>旁证</p>")
    first, other = [b["block_id"] for b in blocks(read, doc)]
    doc = update(
        call,
        doc,
        f'<p data-kc-block="{first}">副本</p><p data-kc-block="{first}">唯一</p>'
        f'<p data-kc-block="{other}">旁证</p>',
    )
    assert blocks(read, doc, block_id=first)[0]["position"] == 1
    doc = update(call, doc, f'<p>唯一</p><p data-kc-block="{other}">旁证</p>')
    assert first not in {b["block_id"] for b in blocks(read, doc)}


def test_template_sensitive_choices_and_discard_leave_no_instance_fields(call, read, library, user):
    from knowledgecenter.models import TemplateUse

    doc = make(call, library, "<p>{{姓名}}</p>", search_enabled=False)
    template = call("kb_save_template", {**base(doc), "name": "私人模板"}).json()
    request = {
        "template_id": template["id"],
        "template_version": template["version"],
        "title": "复用",
        "values": {"姓名": "某位负责人"},
    }
    for mark in ["\u2028", "\u2029", "\u0085"]:
        bad = {**request, "values": {"姓名": "X" + mark + "Y"}}
        assert call("kb_use_template", bad, ok=False).status_code == 422
    saved = call("kb_use_template", request, key="use-one").json()
    assert saved == call("kb_use_template", request, key="use-one").json()
    account = {"account_id": user, "draft_id": saved["id"]}
    private = read("article_read_draft", account)
    assert private["search_enabled"] is False
    with transaction() as db:
        assert db.get(TemplateUse, saved["id"]).properties == request["values"]
    call("article_discard_draft", {**account, "library_id": library, "expected_version": saved["version"]})
    with transaction() as db:
        assert db.get(TemplateUse, saved["id"]) is None
    assert call("kb_use_template", request, key="use-one", ok=False).status_code == 409
    for key in ["constructor", "__proto__", "__v_skip"]:
        invalid = make(call, library, "<p>{{" + key + "}}</p>")
        assert call("kb_save_template", {**base(invalid), "name": "保留字段"}, ok=False).status_code == 422


def test_false_links_and_embedded_line_breaks_never_become_blocks():
    from knowledgecenter.document_block_content import without_code_spans

    href = f"/app/knowledge?id={uuid4()}"
    body = f"![img]({href})\n\\[not a link]({href})\n[yes]({href})"
    assert [len(row.links) for row in Parsed(body, "markdown").blocks] == [0, 0, 1]
    assert not Parsed("https://example.org" + href, "text").blocks[0].links
    assert without_code_spans("\x60" * 50000 + " " + href).endswith(href)
    for format in ("markdown", "text"):
        parsed = Parsed("one\n", format)
        with pytest.raises(Problem):
            parsed.replace(parsed.blocks[0], "split\u2028line")


def test_whole_table_and_cells_are_addressable_without_double_counting_links(call, read, library):
    target = make(call, library)
    doc = make(
        call,
        library,
        f"<table><tr><th>项目</th><th>结果</th></tr>"
        f'<tr><td><p><a href="/app/knowledge?id={target["id"]}">验收</a></p></td><td>合格</td></tr></table>',
    )
    items = blocks(read, doc)
    assert [row["kind"] for row in items] == ["table", "cell", "cell", "cell", "cell"]
    assert items[0]["text"] == "项目 | 结果\n验收 | 合格"
    assert not any(row["editable"] for row in items)
    assert len(read("kb_document_links", {"document_id": doc["id"]})["items"]) == 1
    article = read("kb_read_article", {"document_id": doc["id"], "with_blocks": True})
    edited = update(call, doc, article["body"].replace("合格", "通过"))
    assert [row["block_id"] for row in blocks(read, edited)] == [row["block_id"] for row in items]
    assert blocks(read, edited, block_id=items[0]["block_id"])[0]["text"].endswith("通过")


def test_excerpt_budget_resumes_without_duplicates(call, read, library):
    from knowledgecenter.models import Document

    targets = [make(call, library, "<p>目标</p>") for _ in range(3)]
    body = ""
    for target in targets:
        anchor = blocks(read, target)[0]["block_id"]
        body += f'<p><a href="/app/knowledge?id={target["id"]}&block={anchor}">查看</a></p>'
    source = make(call, library, body)
    # Simulate substantial byte sizes without adding binary fixtures to the repo.
    with transaction() as db:
        for doc in targets:
            db.get(Document, doc["id"]).byte_size = 18 * 1024 * 1024
    params = {"document_id": source["id"]}
    seen = []
    for i in range(3):
        page = read("kb_document_links", {**params, "offset": i})
        assert len(page["items"]) == 1
        assert page["next_offset"] == (i + 1 if i < 2 else None)
        seen.append(page["items"][0]["document_id"])
    assert set(seen) == {doc["id"] for doc in targets}


def test_0029_matches_schema_and_rejects_lossy_downgrade(call, read, library, user):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from knowledgecenter.models import ArticleDraft

    doc = make(call, library)
    identity = {"draft_id": str(uuid4()), "account_id": user}
    call(
        "article_save_draft",
        {
            **identity,
            "library_id": library,
            "document_id": doc["id"],
            "base_hash": doc["content_hash"],
            "base_version": doc["lifecycle_version"],
            "body": "<p>私人草稿</p>",
            "title": doc["title"],
            "expected_version": 0,
            "format": "html",
        },
    )
    config = Config("alembic.ini")
    with pytest.raises(RuntimeError, match="reviewed checkpoint"):
        command.downgrade(config, "0028")
    with transaction() as db:
        assert db.scalar(text("select version_num from alembic_version")) == "0029"
        # Only the synthetic row is reset to the exact NULLs present in 0028.
        db.execute(
            text("UPDATE document_versions SET block_map = NULL WHERE document_id = :id"), {"id": doc["id"]}
        )
    command.downgrade(config, "0028")
    command.upgrade(config, "head")
    command.check(config)
    with transaction() as db:
        assert db.get(ArticleDraft, identity["draft_id"]).block_plan is None
        saved = db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == doc["id"]))
        assert saved.block_map is None and saved.content_hash == doc["content_hash"]
    assert read("article_read_draft", identity)["body"] == "<p>私人草稿</p>"
    assert blocks(read, doc)[1]["text"] == "七天"


def test_loose_html_and_nested_list_survive_first_edit(call, read, library):
    target = make(call, library)
    link = f'<a href="/app/knowledge?id={target["id"]}">来源</a>'
    source = make(
        call,
        library,
        f"前言{link}<ul><li>一级{link}<ul><li>二级</li></ul></li></ul>"
        f"<table><tr><td>第一格</td><td>第二格</td></tr></table><div>尾声</div>",
    )
    rows = blocks(read, source)
    assert [r["text"] for r in rows] == [
        "前言来源",
        "一级来源",
        "二级",
        "第一格 | 第二格",
        "第一格",
        "第二格",
        "尾声",
    ]
    assert [r["kind"] for r in rows] == ["paragraph", "list", "list", "table", "cell", "cell", "paragraph"]
    assert len(read("kb_document_links", {"document_id": source["id"]})["items"]) == 2
    html = read("kb_read_article", {"document_id": source["id"], "with_blocks": True})["body"]
    soup = BeautifulSoup(html, "html.parser")
    assert soup.select_one("li > p")["data-kc-block"] == rows[1]["block_id"]
    assert soup.select_one("td > p")["data-kc-block"] == rows[4]["block_id"]
    changed = update(call, source, html.replace("二级", "下级").replace("第一格", "甲"))
    assert [r["block_id"] for r in blocks(read, changed)] == [r["block_id"] for r in rows]


def test_template_addresses_and_proposals_cannot_create_internal_edges(call, read, library):
    path = f"/app/knowledge?id={uuid4()}"
    for body in ("[点击]({{url}})", "[点](\n{{url}})", "[引用]: {{url}}", '<a href="{{url}}">'):
        invalid = make(call, library, body, format="markdown")
        assert call("kb_save_template", {**base(invalid), "name": "无效"}, ok=False).status_code == 422
    doc = make(call, library, "详情 {{字段}}", format="text")
    tpl = call("kb_save_template", {**base(doc), "name": "字段"}).json()
    values = {"template_id": tpl["id"], "template_version": 1, "values": {"字段": path}}
    assert call("kb_use_template", {**values, "title": "字段"}, ok=False).status_code == 422
    safe = make(call, library, "负责人 {{名称}}", format="markdown")
    markdown = call("kb_save_template", {**base(safe), "name": "负责人"}).json()
    preview = read(
        "kb_preview_template",
        {"template_id": markdown["id"], "template_version": 1, "values": {"名称": f"[link]({path})"}},
    )
    assert not Parsed(preview["text"], "markdown").blocks[0].links
    for kind in ("text", "markdown"):
        parsed = Parsed("普通文字", kind)
        with pytest.raises(Problem, match="站内链接"):
            parsed.replace(parsed.blocks[0], path)


def test_mcp_tools_require_overlapping_grants():
    from knowledgecenter.mcp_server import has_scope

    def tools(scopes):
        actor = Actor("user", "client:test", kind="ai", scopes=scopes)
        return [key for key in ("kb:read", "kb:structure", "kb:propose") if has_scope(actor, key)]

    assert tools({"kb:structure": ["*"], "kb:propose": ["*"]}) == []
    assert tools({"kb:read": ["A"], "kb:structure": ["B"], "kb:propose": ["A"]}) == ["kb:read"]
    assert tools({"kb:read": ["A"], "kb:structure": ["*"], "kb:propose": ["B"]}) == [
        "kb:read",
        "kb:structure",
    ]
    assert tools({"kb:read": ["A"], "kb:structure": ["A", "B"], "kb:propose": ["A"]}) == [
        "kb:read",
        "kb:structure",
        "kb:propose",
    ]


def test_scanned_articles_keep_stable_anchors_and_verify_reused_revisions(client, read, library, monkeypatch):
    import hashlib

    from test_assistant_results import start, tool
    from test_imports_documents import worker

    from knowledgecenter.config import settings
    from knowledgecenter.embedding import chunk_id
    from knowledgecenter.knowledge import CHUNK_VERSION, PARSER_VERSION
    from knowledgecenter.models import Library

    headers = worker(client)
    with transaction() as db:
        lib = db.get(Library, library)
        directory, source_id = lib.directory, lib.source_id
    path = settings().source_root / directory / "scan.md"

    def scan(body):
        raw = body.encode()
        path.write_bytes(raw)
        checksum = hashlib.sha256(raw).hexdigest()
        response = client.post(
            "/internal/v1/scan",
            headers=headers,
            json={
                "scan_id": str(uuid4()),
                "library_id": library,
                "source_id": source_id,
                "healthy": True,
                "files": [{"path": path.name, "sha256": checksum, "size": len(raw)}],
            },
        )
        assert response.json()["files"] == 1
        doc = read("kb_list_documents", {"library_id": library})["items"][0]
        job = client.post("/internal/v1/jobs/claim", headers=headers, json={}).json()["job"]
        revision = hashlib.sha256(
            (checksum + PARSER_VERSION + CHUNK_VERSION + settings().embedding_revision).encode()
        ).hexdigest()
        return doc, {
            "job_id": job["id"],
            "lease_token": job["lease_token"],
            "content_hash": checksum,
            "revision": revision,
            "model_revision": settings().embedding_revision,
            "chunks": [{"id": chunk_id(doc["id"], revision, 0), "text": body, "location": {"line_start": 1}}],
        }

    def publish(payload):
        return client.post("/internal/v1/jobs/publish", headers=headers, json=payload)

    a = "七天内处理\n\n以书面回执为准"
    first, payload = scan(a)
    pending = blocks(read, first)
    anchor = pending[0]["block_id"]
    assert publish(payload).status_code == 200
    initial = read("kb_read_blocks", base(first))
    assert initial["version_id"] and pending == initial["items"]
    href = f"/app/knowledge?id={first['id']}&block={anchor}"
    b = f"# 处理时限\n\n七天内处理\n\n[查看]({href})"
    second, payload = scan(b)
    assert second["lifecycle_version"] > first["lifecycle_version"]
    assert blocks(read, second)[1]["block_id"] == anchor
    run = start(client, monkeypatch)
    captured = tool(run["id"], "kb_read_blocks", base(second))["items"][1]
    assert publish(payload).status_code == 200
    assert path.read_text() == b
    assert blocks(read, second)[1]["block_id"] == anchor
    lookup = {"document_id": first["id"], "direction": "incoming", "block_id": anchor}
    assert read("kb_document_links", lookup)["items"][0]["excerpt"] == "[查看](" + href + ")"
    third, again = scan(a)
    assert third["lifecycle_version"] > second["lifecycle_version"]
    assert read("kb_document_links", lookup)["items"] == []
    # Reusing the original parser result must still prove the file is current.
    path.write_text("Changed between scan and publish")
    assert publish(again).status_code == 409
    path.write_text(a)
    assert publish(again).status_code == 200
    current = read("kb_read_blocks", base(third))
    assert current["version_id"] != initial["version_id"]
    assert current["items"][0]["block_id"] == anchor
    assert read("kb_list_source_versions", {"document_id": first["id"]})["total"] == 3
    evidence = client.get("/api/v1/assistant/sources/" + captured["source_id"]).json()
    assert evidence["text"] == "七天内处理" and evidence["historical"]
    assert client.post("/api/v1/query/kb_read_blocks", json=base(first)).status_code == 409


def test_block_structure_limits_are_inclusive_and_count_unicode():
    from knowledgecenter.document_block_content import MAX_BLOCKS, MAX_EDIT, MAX_LINKS

    body = "\n".join(str(i) for i in range(MAX_BLOCKS))
    assert len(Parsed(body, "text").blocks) == MAX_BLOCKS
    link = f'<a href="/app/knowledge?id={uuid4()}">参考</a>'
    assert len(Parsed(f"<p>{link * MAX_LINKS}</p>", "html").blocks[0].links) == MAX_LINKS
    for value, fmt in [(body + "\nmore", "text"), (f"<p>{link * (MAX_LINKS + 1)}</p>", "html")]:
        with pytest.raises(Problem) as error:
            Parsed(value, fmt)
        assert error.value.code == "block_limit" and error.value.status == 413
    for size in (MAX_EDIT, MAX_EDIT + 1):
        block = Parsed("🙋" * size, "text").blocks[0]
        assert block.editable == (size == MAX_EDIT)
        assert block.exported("doc", 0)["truncated"] == (size > MAX_EDIT)


def test_editor_metadata_has_bounded_headroom_but_is_charged_to_drafts(
    call, read, library, user, monkeypatch
):
    from knowledgecenter import article_content, article_drafts

    # The transport must accept the 20 MiB original plus server-generated IDs.
    # Exercise the same transition on a smaller byte budget in the database.
    for module in (article_content, article_drafts):
        monkeypatch.setattr(module, "ARTICLE_MAX_BYTES", 2048)
    doc = make(call, library, "".join(f"<p>Line {n}</p>" for n in range(40)))
    before = blocks(read, doc, limit=100)
    body = read("kb_read_article", {"document_id": doc["id"], "with_blocks": True})["body"]
    assert len(body.encode()) > 2048
    identity = {"draft_id": str(uuid4()), "account_id": user}
    payload = {
        **identity,
        "title": doc["title"],
        "library_id": library,
        "document_id": doc["id"],
        "base_hash": doc["content_hash"],
        "base_version": doc["lifecycle_version"],
        "format": "html",
        "expected_version": 0,
        "body": body.replace("Line 0<", "Edit 0<"),
    }
    # Neither visible content nor copies of a single ID may bypass the limit.
    marker = f'data-kc-block="{before[0]["block_id"]}"'
    for oversized in (body + "x" * 2048, marker * 50, f"<p {marker}>a</p>" * 50):
        assert call("article_save_draft", {**payload, "body": oversized}, ok=False).status_code == 413
    result = call("article_save_draft", payload).json()
    assert result["byte_size"] == len(payload["body"].encode()) + len(doc["title"].encode())
    published = call("kb_publish_draft", {**identity, "expected_version": result["version"]}).json()[
        "document"
    ]
    actual = read("kb_read_article", {"document_id": published["id"]})["body"]
    assert "data-kc-block" not in actual and "Edit 0" in actual
    assert [b["block_id"] for b in blocks(read, published, limit=100)] == [b["block_id"] for b in before]
    with pytest.raises(Problem) as error:
        article_content.pack_article("Title", "", f"<p {marker}>" + "a" * 2028 + "</p>")
    assert error.value.code == "article_too_large"
