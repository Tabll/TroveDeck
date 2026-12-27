"""Regression cases for immutable v1 parsers, structured text, worker context and safe cutover."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from docx import Document as WordDocument
from test_embedding import decision, snapshot, start
from test_embedding import runtime as embedding_runtime

from knowledgecenter import embedding, worker
from knowledgecenter.article_content import pack_article
from knowledgecenter.common import Problem
from knowledgecenter.db import transaction
from knowledgecenter.document_structure import CHUNK_VERSION, LEGACY_CHUNK_VERSION
from knowledgecenter.models import EmbeddingBinding, Library
from knowledgecenter.parsers import parse

runtime = embedding_runtime


def test_structured_html_and_immutable_embedding(tmp_path):
    page = tmp_path / "refund.html"
    page.write_bytes(
        pack_article(
            "收件与退款",
            "",
            """
        <h2>退款</h2><p>原卡退回需要<strong>五个</strong><em>工作日</em>。</p>
        <ul><li><p>节假日<a href="https://example.org">顺延</a>。</p></li></ul>
        <table><tr><th>渠道</th><th>时限</th></tr><tr><td>余额</td><td>当天</td></tr></table>""",
        )
    )
    chunks = parse(page)
    assert [c["text"] for c in chunks] == [
        "退款",
        "原卡退回需要五个工作日。",
        "节假日顺延。",
        "渠道 | 时限",
        "渠道 | 时限\n余额 | 当天",
    ]
    assert chunks[2]["location"]["kind"] == "list"
    assert chunks[-1]["location"]["row"] == 2 and chunks[-1]["location"]["heading_path"] == ["退款"]
    target = embedding.local_descriptor()
    assert worker.embedding_item(chunks[1], target) == {"text": "退款\n原卡退回需要五个工作日。"}
    assert chunks[1]["text"] == "原卡退回需要五个工作日。"
    assert worker.embedding_item(chunks[0], target) == {"text": "退款"}
    assert worker.embedding_item(chunks[1], {}) == {"text": chunks[1]["text"]}
    legacy = parse(page, structure_version=LEGACY_CHUNK_VERSION)
    assert [item["text"] for item in legacy[:4]] == ["收件与退款", "收件与退款", "退款", "原卡退回需要"]
    assert legacy[0]["location"] == {"line_start": 1, "line_end": 1, "character_start": 0}


def test_external_html_skips_hidden_content_and_bounds_tables(tmp_path):
    path = tmp_path / "article.htm"
    path.write_text("""<head><title>Title</title></head><body><nav>ignore</nav><section>Before
        <div><strong>some</strong> work<br>done</div></section><!--ignore--><p><img alt="Description"></p>
        <pre>  a = 3\n  b = 4</pre><table><tr><td colspan="99999999">X</td></tr><tr><td>Y</td></tr></table>
        <iframe src="https://example.invalid">ignore</iframe><script>ignore</script>""")
    assert [item["text"] for item in parse(path)] == [
        "Before",
        "some work\ndone",
        "Description",
        "  a = 3\n  b = 4",
        "X",
        "Y",
    ]
    path.write_text("<p>pass<strong>word</strong> = synthetic-super-secret-value</p>")
    with pytest.raises(Problem, match="疑似凭据"):
        parse(path)


def test_markdown_keeps_code_paragraph_and_table_locations(tmp_path):
    path = tmp_path / "article.md"
    path.write_text(
        "# API\n## 手册\n见第一行\n下一行\n\n```python\n  # No section\n  return x\n```\n"
        "类型 | 编号\n:--- | ---:\n示例 | CL-042\n## 备注\n- A\n- B\n"
    )
    parts = parse(path)
    assert parts[2]["text"] == "见第一行\n下一行"
    assert parts[2]["location"]["line_end"] == 4
    assert parts[3]["text"] == "```python\n  # No section\n  return x\n```"
    assert parts[3]["location"]["language"] == "python"
    row = parts[5]
    assert row["text"] == "类型 | 编号\n示例 | CL-042"
    assert row["location"] == {
        "line_start": 12,
        "line_end": 12,
        "heading_path": ["API", "手册"],
        "kind": "table",
        "row": 2,
        "table": 1,
        "header_line": 10,
        "character_start": 0,
        "character_end": len(row["text"]),
    }
    assert parts[-1]["location"]["heading_path"] == ["API", "备注"]
    assert parts[-1]["location"]["kind"] == "list"
    path.write_text("a" * 620)
    assert len(parse(path)) == 1
    assert len(parse(path, structure_version=LEGACY_CHUNK_VERSION)) == 2
    source = "\n".join("line " + str(i) + "。" * 40 for i in range(150))
    path.write_text(source)
    chunks = parse(path)
    assert all(0 < len(item["text"]) <= 640 for item in chunks)
    for item in chunks:
        loc = item["location"]
        assert item["text"] == source[loc["character_start"] : loc["character_end"]]
        assert loc["line_start"] == 1 + source.count("\n", 0, loc["character_start"])
        assert loc["line_end"] == 1 + source.count("\n", 0, loc["character_end"])
    assert chunks[-1]["location"]["character_end"] == len(source)


def test_word_tables_in_reading_order(tmp_path):
    path = tmp_path / "guide.docx"
    doc = WordDocument()
    doc.add_heading("Limits", level=2)
    table = doc.add_table(rows=2, cols=2)
    for r, values in enumerate([["type", "seconds"], ["retry", "10"]]):
        for c, value in enumerate(values):
            table.cell(r, c).text = value
    doc.add_paragraph("After")
    doc.save(path)
    parts = parse(path)
    assert [p["text"] for p in parts] == ["Limits", "type | seconds", "type | seconds\nretry | 10", "After"]
    assert parts[2]["location"]["heading_path"] == ["Limits"]


def test_versioned_corpus_containment():
    path = Path(__file__).resolve().parents[1] / "tools" / "qa" / "retrieval" / "score.py"
    result = subprocess.check_output([sys.executable, str(path), "--compare"], text=True)
    summary = json.loads(result)["single_chunk_containment_only"]
    assert summary[LEGACY_CHUNK_VERSION]["fully_contained_units"] == 36
    assert summary[CHUNK_VERSION]["fully_contained_units"] == 40
    assert not summary[CHUNK_VERSION]["incomplete_cases"]


def test_synthetic_preview_separates_original_evidence_and_heading_context():
    path = Path(__file__).resolve().parents[1] / "tools" / "qa" / "retrieval" / "score.py"
    command = [sys.executable, str(path), "--preview"]
    output = json.loads(subprocess.check_output([*command, "F1"], text=True))
    assert "<strong>" in output["original"]
    parts = output["versions"][CHUNK_VERSION]
    refund = next(part for part in parts if "原卡退回" in part["text"])
    assert refund["text"] == "方式 | 质检通过后到账时间\n原卡退回 | 五个工作日"
    assert refund["embedding_text"] == "退款\n" + refund["text"]
    for invalid in ("H1", "../README.md"):
        rejected = subprocess.run([*command, invalid], capture_output=True, text=True)
        assert rejected.returncode and not rejected.stdout


def test_worker_and_service_preserve_verbatim_code_indentation(call, read, runtime):
    index, sent, _, work = runtime
    library_id = read("kb_list_libraries")["items"][0]["id"]
    with transaction() as db:
        db.get(Library, library_id).online = True
    doc = call(
        "kb_create_article",
        {"library_id": library_id, "title": "示例", "body": "<pre><code>    return 42</code></pre>"},
    ).json()
    worker.process(work("jobs/claim", {})["job"], index)
    excerpt = read("kb_read_document", {"document_id": doc["id"]})["items"][0]
    assert excerpt["text"] == "    return 42"
    assert excerpt["location"]["character_start"] == 0
    assert any(item["text"] == excerpt["text"] for _, group, _ in sent for item in group)


def test_same_model_migration_pins_old_binding_and_preserves_prior_chunks(client, call, read, runtime):
    index, sent, _, work = runtime
    library_id = read("kb_list_libraries")["items"][0]["id"]
    with transaction() as db:
        db.get(Library, library_id).online = True
        binding = db.get(EmbeddingBinding, "knowledge")
        legacy = {**binding.current, "parser_version": "kc-parse-1"}
        legacy.pop("chunk_version")
        binding.current = legacy
    doc = call(
        "kb_create_article",
        {
            "library_id": library_id,
            "title": "政策",
            "body": "<h2>时间</h2><p>签收后<strong>七天</strong>内。</p>",
        },
    ).json()
    job = work("jobs/claim", {})["job"]
    assert "chunk_version" not in job["embedding"]
    worker.process(job, index)
    previous = read("kb_read_document", {"document_id": doc["id"]})
    old = previous["items"][0]
    assert (
        previous["revision"]
        == hashlib.sha256(
            (doc["content_hash"] + "kc-parse-1" + "kc-structure-1" + legacy["revision"]).encode()
        ).hexdigest()
    )
    for action in ("cancel", "switch"):
        sent.clear()
        migration = start(client, None)
        assert migration["destination"]["chunk_version"] == CHUNK_VERSION
        worker.process(work("jobs/claim", {})["job"], index)
        assert any(item["text"] == "时间\n签收后七天内。" for _, group, _ in sent for item in group)
        assert read("kb_read_document", {"document_id": doc["id"]})["revision"] == old["revision"]
        decision(client, snapshot(client)["migrations"][0], action)
        if action == "cancel":
            assert snapshot(client)["current"] == legacy
    current = read("kb_read_document", {"document_id": doc["id"]})
    assert current["revision"] != old["revision"] and current["items"][-1]["text"] == "签收后七天内。"
    reread = read("kb_read_chunk", {"revision": old["revision"], "chunk_id": old["chunk_id"]})["items"][0]
    assert reread["text"] == old["text"] and reread["historical"]
    assert reread["freshness"] == "current" and not reread["is_active_revision"]
