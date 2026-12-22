"""Compare two CPU runtimes against identical, hash-verified offline BGE-M3 weights."""

import argparse
import json
import math
import os
import subprocess
from pathlib import Path

PROBE = """
import importlib.metadata, json, time
import server
texts = [
    "花园晚上几点开放？", "花园开放时间为每天十八点至二十二点。",
    "请问怎么恢复保险库？", "保险库通过独立恢复材料恢复机器密钥。",
    "公积金每月缴纳比例", "住房公积金个人和单位按月缴纳，账本精确记录金额。",
    "How do I restore an encrypted backup?", "Restore the checkpoint and revoke old access tokens.",
    "今天的待办还有哪些？", "今天需要整理文章并核对账本的账户余额。",
    "SELECT amount FROM ledger WHERE currency = 'CNY';", "中文 English 数字 2026-10-13 🙂 ＡＢＣ",
]
tick = time.monotonic()
server.load()
items = []
for offset in range(0, len(texts), 4):
    items.extend(server.encode(texts[offset:offset+4])["items"])
tokens = server.tokenizer(texts, padding=False, truncation=False)["input_ids"]
try:
    server.encode(["中文测试。" * 1500])
except ValueError as error:
    assert str(error) == "input_token_limit"
else:
    raise AssertionError("token limit not enforced")
print(json.dumps({"revision": server.REVISION, "tokens": tokens, "items": items,
    "versions": {name: importlib.metadata.version(name) for name in ("torch", "transformers", "tokenizers", "huggingface-hub")},
    "elapsed_seconds": round(time.monotonic()-tick, 3), "token_limit_enforced": True}))
"""


def cosine(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True)) / math.sqrt(
        sum(a * a for a in left) * sum(b * b for b in right)
    )


def probe(image, directory):
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--platform",
            "linux/amd64",
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--memory",
            "6g",
            "--cpus",
            "2",
            "--pids-limit",
            "100",
            "--tmpfs",
            "/tmp:size=256m",
            "-v",
            str(directory.resolve()) + ":/model:ro",
            "-e",
            "KB_EMBEDDING_REVISION=5617a9f61b028005a4858fdac845db406aefb181",
            image,
            "python",
            "-",
        ],
        input=PROBE,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode:
        raise RuntimeError("model_probe_failed: " + result.stderr[-5000:])
    return json.loads(result.stdout.strip().splitlines()[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-image", required=True)
    parser.add_argument("--new-image", required=True)
    parser.add_argument("--model-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    before = probe(args.old_image, args.model_directory)
    after = probe(args.new_image, args.model_directory)
    assert before["revision"] == after["revision"]
    assert before["tokens"] == after["tokens"], "tokenizer changed; do not reuse the existing index"
    dense_differences, sparse_differences, similarities = [], [], []
    for old, new in zip(before["items"], after["items"], strict=True):
        assert len(old["dense"]) == len(new["dense"]) == 1024
        assert old["sparse"].keys() == new["sparse"].keys(), "lexical vocabulary changed"
        dense_differences.extend(abs(a - b) for a, b in zip(old["dense"], new["dense"], strict=True))
        sparse_differences.extend(abs(value - new["sparse"][key]) for key, value in old["sparse"].items())
        similarities.append(cosine(old["dense"], new["dense"]))
    # Compare the actual retrieval ordering as well as pointwise numerical compatibility.
    ranking_equal = all(
        sorted(
            range(len(before["items"])),
            key=lambda j: cosine(query["dense"], before["items"][j]["dense"]),
            reverse=True,
        )
        == sorted(
            range(len(after["items"])),
            key=lambda j: cosine(after["items"][i]["dense"], after["items"][j]["dense"]),
            reverse=True,
        )
        for i, query in enumerate(before["items"])
    )
    report = {
        "old_versions": before["versions"],
        "new_versions": after["versions"],
        "revision": after["revision"],
        "samples": len(after["items"]),
        "identical_token_ids": True,
        "identical_sparse_keys": True,
        "max_dense_difference": max(dense_differences),
        "max_sparse_difference": max(sparse_differences),
        "minimum_cosine": min(similarities),
        "identical_dense_rankings": ranking_equal,
        "token_limit_enforced": before["token_limit_enforced"] and after["token_limit_enforced"],
    }
    report["passed"] = (
        max(dense_differences) < 2e-5
        and max(sparse_differences) < 2e-5
        and min(similarities) > 0.999999
        and ranking_equal
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    if not report["passed"]:
        raise SystemExit("Embedding output changed; create a matching new collection before deployment")


if __name__ == "__main__":
    main()
