"""Download upstream artifacts on the development host when server egress is unavailable."""

import hashlib
import json
import subprocess
from pathlib import Path

revision = "5617a9f61b028005a4858fdac845db406aefb181"
root = Path(".local/model")
root.mkdir(parents=True, exist_ok=True)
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
    path = root / name
    if not path.exists():
        partial = path.with_suffix(path.suffix + ".partial")
        subprocess.run(
            [
                "curl",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "3",
                "--connect-timeout",
                "20",
                "--continue-at",
                "-",
                "--output",
                str(partial),
                "https://huggingface.co/BAAI/bge-m3/resolve/" + revision + "/" + name,
            ],
            check=True,
        )
        partial.replace(path)
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            checksum.update(block)
    hashes[name] = checksum.hexdigest()
    print(name, path.stat().st_size, flush=True)
(root / "manifest.json").write_text(
    json.dumps({"model": "BAAI/bge-m3", "revision": revision, "sha256": hashes}, indent=2)
)
print("MODEL_DOWNLOAD_COMPLETE", flush=True)
