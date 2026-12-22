"""Send only application source and built assets, never local credentials or evidence."""

import argparse
import subprocess
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--prepare-only", action="store_true")
args = parser.parse_args()
archive = root / ".local/release.tar.gz"
paths = [
    "pyproject.toml",
    "LICENSE",
    "uv.lock",
    "src",
    "alembic.ini",
    "migrations",
    "deploy",
    "services",
    ".dockerignore",
    "web/dist",
    "web/package-lock.json",
]


def safe(info):
    return (
        None if "__pycache__" in info.name or info.name.endswith(".pyc") or "/vendor" in info.name else info
    )


with tarfile.open(archive, "w:gz") as tar:
    for name in paths:
        tar.add(root / name, arcname=name, filter=safe)
if not args.prepare_only:
    subprocess.run(
        [
            "scp",
            "-F",
            str(root / ".local/access/ssh_config"),
            str(archive),
            "kc-local:knowledgecenter-release.tar.gz",
        ],
        check=True,
    )
print(
    "Application bundle prepared" if args.prepare_only else "Application bundle transferred",
    archive.stat().st_size,
    "bytes",
)
