"""Offline index maintenance: prepare a shadow collection, switch SQL pointers, or roll back.

The host wrapper stops both writers and changes model/configuration as one maintenance operation.
Prepared chunks never become visible until activation commits. Old collections are retained.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx
from qdrant_client import models as qm
from sqlalchemy import select

from .config import settings
from .db import transaction
from .embedding import LEGACY_CHUNK_VERSION
from .knowledge import qdrant
from .models import Chunk, Document, Revision


def save(path, plan):
    temporary = path.with_suffix(".next")
    temporary.write_text(json.dumps(plan, indent=2))
    temporary.chmod(0o600)
    temporary.replace(path)


def prepare(path, source_collection):
    cfg = settings()
    if cfg.collection == source_collection:
        raise ValueError("shadow_collection_must_be_new")
    client = qdrant()
    if path.exists():
        plan = json.loads(path.read_text())
        if plan["collection"] != cfg.collection or plan["revision"] != cfg.embedding_revision:
            raise ValueError("plan_configuration_mismatch")
    else:
        if client.collection_exists(cfg.collection):
            raise ValueError("target_collection_already_exists")
        with transaction() as db:
            docs = db.scalars(
                select(Document).where(Document.deleted_at.is_(None), Document.active_revision.is_not(None))
            ).all()
            entries = [
                {
                    "document_id": doc.id,
                    "library_id": doc.library_id,
                    "source_revision": doc.active_revision,
                    "content_hash": doc.content_hash,
                }
                for doc in docs
            ]
        plan = {
            "format": 1,
            "state": "building",
            "source_collection": source_collection,
            "collection": cfg.collection,
            "revision": cfg.embedding_revision,
            "entries": entries,
        }
        save(path, plan)
    if not client.collection_exists(cfg.collection):
        client.create_collection(
            cfg.collection,
            vectors_config={"dense": qm.VectorParams(size=1024, distance=qm.Distance.COSINE)},
            sparse_vectors_config={
                "sparse": qm.SparseVectorParams(index=qm.SparseIndexParams(on_disk=False))
            },
        )
    for name in ["library_id", "document_id", "revision"]:
        client.create_payload_index(
            cfg.collection, name, field_schema=qm.PayloadSchemaType.KEYWORD, wait=True
        )
    for entry in plan["entries"]:
        with transaction() as db:
            source = db.scalar(
                select(Revision).where(
                    Revision.document_id == entry["document_id"],
                    Revision.revision == entry["source_revision"],
                )
            )
            if not source or not source.content_hash:
                raise ValueError("immutable_source_required")
            parser_version = source.parser_version
            target_revision = hashlib.sha256(
                (source.content_hash + parser_version + LEGACY_CHUNK_VERSION + cfg.embedding_revision).encode()
            ).hexdigest()
            chunks = [
                {
                    "id": str(
                        uuid5(NAMESPACE_URL, f"{entry['document_id']}:{target_revision}:{chunk.position}")
                    ),
                    "position": chunk.position,
                    "text": chunk.text,
                    "location": chunk.location,
                }
                for chunk in db.scalars(
                    select(Chunk)
                    .where(
                        Chunk.document_id == entry["document_id"], Chunk.revision == entry["source_revision"]
                    )
                    .order_by(Chunk.position)
                )
            ]
        for offset in range(0, len(chunks), 4):
            group = chunks[offset : offset + 4]
            response = httpx.post(
                cfg.model_url + "/embed",
                json={"texts": [chunk["text"] for chunk in group], "priority": "import"},
                timeout=180,
            )
            response.raise_for_status()
            encoded = response.json()
            if encoded["revision"] != cfg.embedding_revision:
                raise ValueError("model_revision_mismatch")
            points = [
                qm.PointStruct(
                    id=chunk["id"],
                    vector={
                        "dense": vector["dense"],
                        "sparse": qm.SparseVector(
                            indices=[int(k) for k in vector["sparse"]], values=list(vector["sparse"].values())
                        ),
                    },
                    payload={
                        "document_id": entry["document_id"],
                        "library_id": entry["library_id"],
                        "revision": target_revision,
                    },
                )
                for chunk, vector in zip(group, encoded["items"], strict=True)
            ]
            client.upsert(cfg.collection, points, wait=True)
        count = client.count(
            cfg.collection,
            count_filter=qm.Filter(
                must=[
                    qm.FieldCondition(key="document_id", match=qm.MatchValue(value=entry["document_id"])),
                    qm.FieldCondition(key="revision", match=qm.MatchValue(value=target_revision)),
                ]
            ),
            exact=True,
        ).count
        if count != len(chunks):
            raise ValueError("incomplete_shadow_index")
        with transaction() as db:
            if not db.scalar(
                select(Revision).where(
                    Revision.document_id == entry["document_id"], Revision.revision == target_revision
                )
            ):
                db.add(
                    Revision(
                        document_id=entry["document_id"],
                        revision=target_revision,
                        content_hash=source.content_hash,
                        parser_version=parser_version,
                        model_revision=cfg.embedding_revision,
                        chunk_count=len(chunks),
                    )
                )
                for chunk in chunks:
                    db.add(Chunk(**chunk, document_id=entry["document_id"], revision=target_revision))
        entry["target_revision"] = target_revision
        save(path, plan)
    plan["state"] = "prepared"
    save(path, plan)
    print(json.dumps({"state": "prepared", "documents": len(plan["entries"]), "collection": cfg.collection}))


def switch(path, rollback=False):
    plan = json.loads(path.read_text())
    if plan["state"] not in (["active", "prepared", "rolled_back"] if rollback else ["prepared", "active"]):
        raise ValueError("index_plan_not_ready")
    before, after = (
        ("target_revision", "source_revision") if rollback else ("source_revision", "target_revision")
    )
    with transaction() as db:
        for entry in plan["entries"]:
            doc = db.scalar(select(Document).where(Document.id == entry["document_id"]).with_for_update())
            if (
                not doc
                or doc.deleted_at
                or doc.content_hash != entry["content_hash"]
                or doc.active_revision not in {entry[before], entry[after]}
            ):
                raise ValueError("documents_changed_since_index_plan")
            doc.active_revision = entry[after]
    plan["state"] = "rolled_back" if rollback else "active"
    save(path, plan)
    print(json.dumps({"state": plan["state"], "documents": len(plan["entries"])}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "activate", "rollback"])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--source-collection")
    args = parser.parse_args()
    if os.environ.get("KB_MAINTENANCE") != "offline":
        raise SystemExit("Use the host deploy/reindex.py wrapper to stop writers first.")
    from sqlalchemy import inspect

    from .db import engine
    if inspect(engine()).has_table("embedding_bindings"):
        raise SystemExit("This schema uses administrator-managed embedding migrations. Use the settings page.")
    if args.command == "prepare":
        if not args.source_collection:
            raise SystemExit("--source-collection is required")
        prepare(args.plan, args.source_collection)
    else:
        switch(args.plan, rollback=args.command == "rollback")


if __name__ == "__main__":
    main()
