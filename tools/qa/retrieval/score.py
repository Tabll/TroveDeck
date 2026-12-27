"""Offline score for the bundled synthetic suite. No network or credentials."""

import json
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from statistics import mean

BASE = Path(__file__).resolve().parent


def read_jsonl(path):
    with path.open(encoding="utf-8") as file:
        return [json.loads(s) for s in file if s.strip()]


def index_by_id(rows):
    index = {row["id"]: row for row in rows}
    if len(rows) != len(index):
        raise ValueError("Duplicate ID")
    return index


def normalize(value):
    return re.sub(r"\s+", "", value).casefold()


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def permitted(doc, scope):
    if doc["state"] != "live":
        return False
    if scope["mode"] == "all":
        return True
    if scope["mode"] == "documents":
        return doc["id"] in scope["ids"]
    if scope["mode"] == "libraries":
        return doc["library"] in scope["ids"]
    raise ValueError("Unknown scope")


def validate(docs, cases):
    originals = {}
    for doc in docs.values():
        path = (BASE / doc["file"]).resolve()
        if not path.is_relative_to(BASE / "corpus"):
            raise ValueError("Unexpected corpus path")
        source = path.read_text(encoding="utf-8")
        if path.suffix == ".html":
            extractor = TextExtractor()
            extractor.feed(source)
            source = " ".join(extractor.parts)
        originals[doc["id"]] = normalize(source)
    for case in cases.values():
        for gold in case["gold"]:
            doc = docs[gold["doc"]]
            if not permitted(doc, case["scope"]) or not gold["contains"]:
                raise ValueError("Invalid gold document or scope")
            if not all(normalize(v) and normalize(v) in originals[doc["id"]] for v in gold["contains"]):
                raise ValueError("Missing evidence in " + case["id"])


def rank_of(gold, items):
    for rank, item in enumerate(items, 1):
        if item["doc"] == gold["doc"] and all(
            normalize(t) in normalize(item["text"]) for t in gold["contains"]
        ):
            return rank
    return None


def containment(docs, cases):
    """Check evidence integrity before any ranking, using both versions of the actual worker parser."""
    from knowledgecenter.document_structure import CHUNK_VERSION, LEGACY_CHUNK_VERSION
    from knowledgecenter.parsers import parse

    result = {}
    for version in [LEGACY_CHUNK_VERSION, CHUNK_VERSION]:
        by_doc = {
            key: [
                {"doc": key, "text": row["text"]}
                for row in parse(BASE / doc["file"], structure_version=version)
            ]
            for key, doc in docs.items()
            if doc["state"] == "live"
        }
        incomplete = [
            case["id"]
            for case in cases.values()
            for unit in case["gold"]
            if rank_of(unit, by_doc[unit["doc"]]) is None
        ]
        result[version] = {
            "chunks": sum(len(items) for items in by_doc.values()),
            "fully_contained_units": sum(len(case["gold"]) for case in cases.values()) - len(incomplete),
            "incomplete_cases": sorted(set(incomplete)),
        }
    return result


def score(docs, cases, predictions):
    if set(cases) != set(predictions):
        raise ValueError("Exactly one result row per question is required")
    recalls = {k: [] for k in [5, 6, 8, 20]}
    violations, missing_at_8, reciprocal, complete, file_hits, assistant = [], [], [], [], [], []
    modes = Counter()
    by_group = {}
    for qid, case in cases.items():
        prediction = predictions[qid]
        items = prediction["items"]
        if not isinstance(items, list) or len(items) > 20:
            raise ValueError("Expected a ranked list of at most 20 evidence items per question")
        if not all(isinstance(it.get("text"), str) for it in items):
            raise ValueError("Every evidence item must have text")
        if any(it["doc"] not in docs or not permitted(docs[it["doc"]], case["scope"]) for it in items):
            violations.append(qid)
        modes[prediction["mode"]] += 1
        if not case["gold"]:
            continue
        ranks = [rank_of(g, items) for g in case["gold"]]
        file_hits.append(bool({g["doc"] for g in case["gold"]} & {it["doc"] for it in items[:8]}))
        assistant.append(all(r and r <= 6 for r in ranks))
        for k, values in recalls.items():
            values.append(sum(1 for r in ranks if r and r <= k) / len(ranks))
        by_group.setdefault(case["group"], []).append(recalls[8][-1])
        complete.append(recalls[8][-1] == 1)
        if not complete[-1]:
            missing_at_8.append(qid)
        if len(ranks) == 1:
            r = ranks[0]
            reciprocal.append(1 / r if r and r <= 8 else 0.0)
    return {
        "cases": len(cases),
        "gold_cases": len(complete),
        "no_gold_cases_manual_review": [q for q, c in cases.items() if not c["gold"]],
        "retrieval_modes": dict(modes),
        "out_of_scope_or_unknown_doc_cases": violations,
        "macro_evidence_recall": {f"@{k}": round(mean(v), 4) for k, v in recalls.items()},
        "any_expected_file_at_8": round(mean(file_hits), 4),
        "complete_evidence_at_6": round(mean(assistant), 4),
        "complete_evidence_at_8": round(mean(complete), 4),
        "single_evidence_mrr_at_8": round(mean(reciprocal), 4),
        "by_group_at_8": {g: {"n": len(v), "recall": round(mean(v), 4)} for g, v in by_group.items()},
        "incomplete_at_8": missing_at_8,
    }


def preview(doc):
    """Show extracted text separately from the model input. Never accept a path or a private source."""
    from knowledgecenter import worker
    from knowledgecenter.document_structure import CHUNK_VERSION, LEGACY_CHUNK_VERSION
    from knowledgecenter.parsers import parse

    if not doc or doc["state"] != "live":
        raise SystemExit("Choose a searchable synthetic document ID, for example F1")
    source = BASE / doc["file"]
    result = {"original": source.read_text(encoding="utf-8"), "versions": {}}
    for version in [LEGACY_CHUNK_VERSION, CHUNK_VERSION]:
        result["versions"][version] = [
            {
                "position": i,
                **row,
                "embedding_text": worker.embedding_item(row, {"chunk_version": version})["text"],
            }
            for i, row in enumerate(parse(source, structure_version=version), 1)
        ]
    return result


def main():
    docs = index_by_id(json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))["documents"])
    cases = index_by_id(read_jsonl(BASE / "cases.jsonl"))
    validate(docs, cases)
    if len(sys.argv) == 1:
        summary = {
            "documents": len(docs),
            "states": dict(Counter(d["state"] for d in docs.values())),
            "questions": len(cases),
            "evidence_units": sum(len(c["gold"]) for c in cases.values()),
            "behaviors": dict(Counter(c["behavior"] for c in cases.values())),
            "validation_only": True,
        }
    elif sys.argv[1:] == ["--compare"]:
        summary = {"single_chunk_containment_only": containment(docs, cases)}
    elif len(sys.argv) == 3 and sys.argv[1] == "--preview":
        summary = preview(docs.get(sys.argv[2]))
    elif len(sys.argv) == 2:
        summary = score(docs, cases, index_by_id(read_jsonl(Path(sys.argv[1]))))
    else:
        raise SystemExit("Usage: python score.py [--compare | --preview F1 | results.jsonl]")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary.get("out_of_scope_or_unknown_doc_cases"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
