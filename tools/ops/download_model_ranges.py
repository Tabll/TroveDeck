"""Resume from existing prefix; bounded parallel upstream ranges, verified against official LFS OID."""

import concurrent.futures
import hashlib
import json
import os
import signal
import subprocess
from pathlib import Path

root = Path(".local/model")
# Stop only our previous download process and its curl child, preserving its prefix.
processes = []
for line in subprocess.check_output(["ps", "-eo", "pid,ppid,command"], text=True).splitlines()[1:]:
    parts = line.strip().split(None, 2)
    if len(parts) == 3:
        processes.append((int(parts[0]), int(parts[1]), parts[2]))
parents = [
    pid
    for pid, _, cmd in processes
    if cmd.endswith(" tools/ops/download_model_local.py") and "python" in cmd.lower()
]
for parent in parents:
    for pid, ppid, cmd in processes:
        if ppid == parent and "curl" in cmd:
            os.kill(pid, signal.SIGTERM)
    try:
        os.kill(parent, signal.SIGTERM)
    except ProcessLookupError:
        pass
entry = next(
    x for x in json.loads((root / "upstream-tree.json").read_text()) if x["path"] == "pytorch_model.bin"
)
size, expected = entry["size"], entry["lfs"]["oid"]
prefix = root / "pytorch_model.bin.partial"
plan = root / "range-plan.json"
parts = root / "parts"
parts.mkdir(exist_ok=True)
if plan.exists():
    offset = json.loads(plan.read_text())["prefix_size"]
else:
    offset = prefix.stat().st_size if prefix.exists() else 0
    plan.write_text(json.dumps({"prefix_size": offset, "size": size, "sha256": expected}))
chunk = 16 * 1024 * 1024
ranges = [(start, min(start + chunk, size) - 1) for start in range(offset, size, chunk)]
url = "https://huggingface.co/BAAI/bge-m3/resolve/5617a9f61b028005a4858fdac845db406aefb181/pytorch_model.bin"


def download(part):
    start, end = part
    target = parts / str(start)
    if target.exists() and target.stat().st_size == end - start + 1:
        return
    temporary = target.with_suffix(".partial")
    headers = target.with_suffix(".headers")
    for attempt in range(4):
        result = subprocess.run(
            [
                "curl",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--connect-timeout",
                "20",
                "--max-time",
                "600",
                "--range",
                f"{start}-{end}",
                "--max-filesize",
                str(end - start + 1),
                "--dump-header",
                str(headers),
                "--output",
                str(temporary),
                url + f"?download=true&kc_range={start}-{end}",
            ],
            capture_output=True,
        )
        if (
            result.returncode == 0
            and temporary.stat().st_size == end - start + 1
            and f"content-range: bytes {start}-{end}/{size}" in headers.read_text().lower()
        ):
            temporary.replace(target)
            headers.unlink()
            print("range_complete", start, end, flush=True)
            return
    raise RuntimeError("range_failed_" + str(start))


with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
    list(pool.map(download, ranges))
output = root / "pytorch_model.bin.assembled"
checksum = hashlib.sha256()
with output.open("wb") as stream:
    for file in [prefix, *[parts / str(a) for a, b in ranges]]:
        with file.open("rb") as source:
            while block := source.read(1024 * 1024):
                stream.write(block)
                checksum.update(block)
if output.stat().st_size != size or checksum.hexdigest() != expected:
    raise SystemExit("Official model checksum mismatch; nothing published.")
output.replace(root / "pytorch_model.bin")
hashes = {}
for name in [
    "config.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "sentencepiece.bpe.model",
    "sparse_linear.pt",
    "pytorch_model.bin",
]:
    digest = hashlib.sha256()
    with (root / name).open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    hashes[name] = digest.hexdigest()
(root / "manifest.json").write_text(
    json.dumps(
        {"model": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181", "sha256": hashes},
        indent=2,
    )
)
print("MODEL_DOWNLOAD_VERIFIED_COMPLETE", flush=True)
