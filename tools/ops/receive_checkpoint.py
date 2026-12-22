"""Receive one encrypted server checkpoint into restricted, non-overwriting local files."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from uuid import uuid4

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("filename")
args = parser.parse_args()
if not re.fullmatch(r"full-\d{8}T\d{6}Z-[a-f0-9]{8}\.kcb", args.filename):
    raise SystemExit("Expected an exact full checkpoint filename")
root = Path(__file__).resolve().parents[2]
directory = root / ".local/backups"
directory.mkdir(mode=0o700, exist_ok=True)
directory.chmod(0o700)
destinations = {
    "checkpoint.kcb": directory / args.filename,
    "acceptance-state.json": directory / (args.filename.removesuffix(".kcb") + "-state.json"),
}
if any(path.exists() or path.is_symlink() for path in destinations.values()):
    raise SystemExit("Destination exists; no checkpoint was overwritten")
archive = directory / ("transfer-" + uuid4().hex + ".tar")
try:
    subprocess.run(
        [
            sys.executable,
            str(root / "tools/ops/remote.py"),
            str(root / "tools/ops/export_checkpoint.py"),
            "--sudo",
            "--script-arg",
            args.filename,
            "--output-file",
            str(archive),
        ],
        check=True,
    )
    with tarfile.open(archive) as source:
        members = source.getmembers()
        if len(members) != 3 or {m.name for m in members} != {*destinations, "transfer.json"}:
            raise RuntimeError("Unexpected checkpoint archive")
        if any(not m.isfile() or m.size < 1 for m in members):
            raise RuntimeError("Invalid checkpoint archive member")
        for name in ("transfer.json", "acceptance-state.json"):
            if source.getmember(name).size > 65536:
                raise RuntimeError("Oversized checkpoint metadata")
        metadata = json.load(source.extractfile("transfer.json"))
        with source.extractfile("checkpoint.kcb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if (
            metadata["filename"] != args.filename
            or metadata["sha256"] != digest
            or metadata["bytes"] != source.getmember("checkpoint.kcb").size
        ):
            raise RuntimeError("Checkpoint transfer mismatch")
        for name, target in destinations.items():
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "wb") as output, source.extractfile(name) as stream:
                shutil.copyfileobj(stream, output)
                output.flush()
                os.fsync(output.fileno())
    print(
        json.dumps(
            {
                "received": [str(p.relative_to(root)) for p in destinations.values()],
                "sha256_verified": True,
                "bytes": metadata["bytes"],
            }
        )
    )
finally:
    archive.unlink(missing_ok=True)
