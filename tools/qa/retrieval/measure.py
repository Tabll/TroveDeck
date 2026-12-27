"""Exercise local BGE-M3 and a disposable Qdrant collection with temporary PostgreSQL tables."""

import argparse
import hashlib
import json
import math
import os
import re
import time
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid4, uuid5

from score import BASE, index_by_id, permitted, read_jsonl, score, validate

MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def setup():
    database = os.environ.get("KC_TEST_DATABASE", "")
    if not (
        re.fullmatch(r"kc_test_[a-z0-9_]{1,40}", database)
        and os.environ.get("KC_TEST_PORT") == "15440"
        and os.environ.get("KC_TEST_DB_CONTAINER") == "knowledgecenter-dependencies-db-1"
    ):
        raise SystemExit(
            "Set all three variables for a named, isolated PostgreSQL 18 test database on 15440."
        )
    os.environ.update(
        KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{database}",
        KB_MODEL_URL="http://127.0.0.1:16349",
        KB_QDRANT_URL="http://127.0.0.1:16348",
        KB_EMBEDDING_REVISION=MODEL_REVISION,
        KB_ENVIRONMENT="test",
        NO_PROXY="127.0.0.1,localhost",
    )
    from knowledgecenter.config import settings
    from knowledgecenter.db import engine

    cfg, url = settings(), engine().url
    if (
        url.database != database
        or url.host != "127.0.0.1"
        or url.port != 15440
        or cfg.database_url_file
        or cfg.qdrant_api_key_file
        or cfg.sentry_dsn
        or cfg.model_url != "http://127.0.0.1:16349"
        or cfg.qdrant_url != "http://127.0.0.1:16348"
    ):
        raise SystemExit("Refusing non-synthetic settings.")


@contextmanager
def isolated_index(legacy):
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from knowledgecenter import embedding, knowledge
    from knowledgecenter.db import engine
    from knowledgecenter.models import EmbeddingBinding

    with Session(engine()) as db, closing(knowledge.qdrant()) as client:
        # Never truncate or populate real tables. Session.close rolls back even after successful runs.
        for table in ["libraries", "documents", "chunks", "revisions", "embedding_bindings"]:
            db.execute(text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP"))
        target = embedding.local_descriptor()
        if legacy:
            target.pop("chunk_version", None)
            target["parser_version"] = "kc-parse-1"
        target["collection"] = "synthetic_retrieval_" + uuid4().hex
        db.add(EmbeddingBinding(scope="knowledge", current=target, cloud_enabled=False))
        if client.collection_exists(target["collection"]):
            raise SystemExit("Refusing to use an existing collection")
        embedding.ensure_collection(client, target)
        try:
            yield db, client, target
        finally:
            client.delete_collection(target["collection"])


def stable_id(key):
    return str(uuid5(NAMESPACE_URL, "trovedeck:qa:retrieval:" + key))


def populate(db, client, target, docs):
    from qdrant_client import models as qm

    from knowledgecenter import embedding, embedding_provider, worker
    from knowledgecenter.models import Chunk, Document, Library, Revision, now
    from knowledgecenter.parsers import parse

    for library in sorted({v["library"] for v in docs.values()}):
        db.add(
            Library(
                id=stable_id(library),
                name=library,
                directory=library,
                owner_id="another" if library == "other" else "synthetic",
            )
        )
    queue = []
    for key, row in docs.items():
        if row["state"] == "private_draft":
            continue  # A private working copy has no published document or chunks.
        path = BASE / row["file"]
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        revision = embedding.revision_for(checksum, target)
        doc = Document(
            id=stable_id(key),
            library_id=stable_id(row["library"]),
            title=row["title"],
            source_path=path.name,
            content_hash=checksum,
            active_revision=revision,
            status="ready",
            search_enabled=row["state"] != "reading_only",
            deleted_at=now() if row["state"] == "trashed" else None,
        )
        db.add(doc)
        # Older releases had a single parser. Keep the same harness usable against their source tree.
        chunks = (
            parse(path, structure_version=embedding.chunk_version(target))
            if hasattr(embedding, "chunk_version")
            else parse(path)
        )
        db.add(
            Revision(
                document_id=doc.id,
                revision=revision,
                content_hash=checksum,
                parser_version=target["parser_version"],
                model_revision=target["revision"],
                chunk_count=len(chunks),
            )
        )
        for i, part in enumerate(chunks):
            chunk_id = embedding.chunk_id(doc.id, revision, i)
            db.add(Chunk(id=chunk_id, document_id=doc.id, revision=revision, position=i, **part))
            if row["state"] == "live":
                item = (
                    worker.embedding_item(part, target)
                    if hasattr(worker, "embedding_item")
                    else {"text": part["text"]}
                )
                queue.append(
                    (
                        chunk_id,
                        item,
                        {"library_id": doc.library_id, "document_id": doc.id, "revision": revision},
                    )
                )
    db.flush()
    for start in range(0, len(queue), 4):
        batch = queue[start : start + 4]
        vectors = embedding_provider.embed(target, [entry[1] for entry in batch])["vectors"]
        client.upsert(
            target["collection"],
            [
                qm.PointStruct(
                    id=key,
                    payload=payload,
                    vector={
                        "dense": vector["dense"],
                        "sparse": qm.SparseVector(**vector["sparse"]),
                    },
                )
                for (key, _, payload), vector in zip(batch, vectors, strict=True)
            ],
            wait=True,
        )
    return len(queue)


def distractors(folder):
    """Ninety-six similar but non-authoritative pages. They never supply gold facts."""
    templates = [
        ("shop", "退货问卷", "设计异地退货的满意度问卷，收集外省门店的服务反馈。"),
        ("shop", "包裹签收", "快递包裹签收柜增加防晒板，检查回寄窗口的色样。"),
        ("shop", "退款界面", "原卡退款和余额退款两行文字在窄屏显示不全，准备新图标。"),
        ("shop", "冷链维护", "生鲜冷链车辆周五检查轮胎，加急特快柜台更换海报。"),
        ("shop", "仓库盘点", "质检科和仓库退货处申请新的收件条码扫描器。"),
        ("shop", "配送看板", "东区和西区特快运输看板每周一更新字体，经济件用蓝色。"),
        ("tech", "云台采购", "云台控制器备件采购计划，设备编码用于核对到货。"),
        ("tech", "摄影棚", "Studio camera and tripod cases need new labels for the training room."),
        ("tech", "导出按钮", "讨论 export/diagnostics 的背景色，诊断包菜单移到右上角。"),
        ("tech", "青岚展区", "青岚展台附近的照明需要调整，讨论设计公司的工作清单。"),
        ("tech", "会议通知", "项目评审会议室预订通知，打包展示物料前关灯。"),
        ("tech", "离线演示", "Offline export menu: check the text alignment in the design mock-up."),
    ]
    for n in range(96):
        library, title, body = templates[n % len(templates)]
        key = f"D{n:03d}"
        path = folder / f"{key}.txt"
        title = f"{title} · 样片 {n + 1}"
        path.write_text(f"{title}。{body} 培训工单 CX-{n + 500}。", encoding="utf-8")
        yield key, {"id": key, "file": str(path), "title": title, "library": library, "state": "live"}


def measure(legacy=False, verify_six=False, extra=False):
    from knowledgecenter.common import Actor
    from knowledgecenter.knowledge import Search, search

    docs = index_by_id(json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))["documents"])
    cases = index_by_id(read_jsonl(BASE / "cases.jsonl"))
    validate(docs, cases)
    predictions, first_six, times = {}, {}, []
    with TemporaryDirectory() as folder, isolated_index(legacy) as (db, client, target):
        if extra:
            docs.update(distractors(Path(folder)))
        ids = {stable_id(key): key for key in docs}
        count = populate(db, client, target, docs)
        for qid, case in cases.items():
            scope = case["scope"]
            mode = scope["mode"]
            selected = [stable_id(key) for key in scope.get("ids", [])]
            actor = Actor(
                "synthetic",
                "synthetic",
                kind="assistant",
                scopes={"kb:read": selected if mode == "libraries" else ["*"]},
                document_scope={"mode": "documents", "document_ids": selected}
                if mode == "documents"
                else None,
            )
            started = time.perf_counter()
            value = search(db, actor, Search(query=case["question"], top_k=20))
            times.append(round((time.perf_counter() - started) * 1000, 1))

            def prediction(value, scope=scope, qid=qid):
                if value["degraded"] or value["mode"] != "hybrid":
                    raise SystemExit(
                        "Hybrid search unavailable. Refusing to mix fallback and vector metrics."
                    )
                for title in value.get("title_matches", []):
                    if not permitted(docs[ids[title["document_id"]]], scope):
                        raise SystemExit("Out of scope navigation match in " + qid)
                return {
                    "id": qid,
                    "mode": value["mode"],
                    "items": [
                        {"doc": ids[item["document_id"]], "text": item["text"]} for item in value["items"]
                    ],
                }

            predictions[qid] = prediction(value)
            if verify_six:
                first_six[qid] = prediction(search(db, actor, Search(query=case["question"], top_k=6)))
    result = score(docs, cases, predictions)
    result.update(
        parser_version=target["parser_version"],
        live_documents=sum(row["state"] == "live" for row in docs.values()),
        chunks=count,
        model_revision=MODEL_REVISION,
        query_ms={f"p{q}": sorted(times)[math.ceil(len(times) * q / 100) - 1] for q in (50, 95)},
    )
    if verify_six:
        direct = score(docs, cases, first_six)
        result["direct_top_6"] = {
            "complete_evidence": direct["complete_evidence_at_6"],
            "macro_evidence_recall": direct["macro_evidence_recall"]["@6"],
            "out_of_scope_or_unknown_doc_cases": direct["out_of_scope_or_unknown_doc_cases"],
            "no_gold_candidate_documents": {
                qid: [item["doc"] for item in first_six[qid]["items"]]
                for qid in direct["no_gold_cases_manual_review"]
            },
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--legacy-split", action="store_true")
    parser.add_argument("--distractors", action="store_true", help="Add 96 deterministic near-topic pages")
    parser.add_argument(
        "--verify-six", action="store_true", help="Also query directly at the assistant's top_k=6"
    )
    args = parser.parse_args()
    setup()
    summary = measure(args.legacy_split, args.verify_six, args.distractors)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["out_of_scope_or_unknown_doc_cases"] or summary.get("direct_top_6", {}).get(
        "out_of_scope_or_unknown_doc_cases"
    ):
        raise SystemExit(2)
