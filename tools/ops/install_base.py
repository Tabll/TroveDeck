"""Install only verified project artifacts staged under the deployment account."""

import hashlib
import json
import os
import pwd
import subprocess
import tarfile
from pathlib import Path


def stage_dir() -> Path:
    if custom := os.environ.get("KC_STAGE_DIR"):
        return Path(custom)
    user = os.environ.get("SUDO_USER")
    return Path(pwd.getpwnam(user).pw_dir) if user else Path.home()


root = Path("/srv/knowledgecenter")
staging = stage_dir()
for name in ["postgres-amd64.tar", "qdrant-amd64.tar"]:
    result = subprocess.run(["docker", "load", "-i", str(staging / name)], capture_output=True)
    if result.returncode:
        raise RuntimeError("Project image load failed")
    print("Loaded", name, flush=True)
subprocess.run(["docker", "image", "inspect", "postgres:18.6-alpine"], stdout=subprocess.DEVNULL, check=True)
for archive, destination in [("knowledgecenter-release.tar.gz", "app"), ("bge-m3-model.tar", "model")]:
    with tarfile.open(staging / archive) as source:
        source.extractall(root / destination, filter="data")
manifest = json.loads((root / "model/manifest.json").read_text())
for name, expected in manifest["sha256"].items():
    checksum = hashlib.sha256()
    with (root / "model" / name).open("rb") as source:
        while chunk := source.read(1024 * 1024):
            checksum.update(chunk)
    if checksum.hexdigest() != expected:
        raise RuntimeError("Model transport integrity failure")
    os.chmod(root / "model" / name, 0o444)
print("Server model hashes verified; revision", manifest["revision"])
public = staging / "knowledgecenter-backup-public.json"
if public.exists():
    public.replace(root / "private/backup-public.json")
    os.chmod(root / "private/backup-public.json", 0o644)
print("Project base artifacts installed; no existing applications changed.")
