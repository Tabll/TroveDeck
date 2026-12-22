"""Binary stdout only: export one verified encrypted NAS checkpoint for local recovery."""

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path("/srv/knowledgecenter")
sys.path.insert(0, str(ROOT / "app/src"))
from knowledgecenter.storage_guard import require_nas_mount  # noqa: E402 -- host-only shared guard

filename = sys.argv[1] if len(sys.argv) == 2 else ""
if not re.fullmatch(r"full-\d{8}T\d{6}Z-[a-f0-9]{8}\.kcb", filename):
    raise SystemExit("Expected one exact full checkpoint filename")
metadata = json.loads((ROOT / "private/nas-storage.json").read_text())
require_nas_mount(ROOT / "nas/backup", metadata["backup_identity"])
remote, local = ROOT / "nas/backup" / filename, ROOT / "backups" / filename
if remote.is_symlink() or not remote.is_file():
    raise SystemExit("Checkpoint must be a regular encrypted NAS file")
with remote.open("rb") as source:
    if local.is_file():
        with local.open("rb") as comparison:
            if hashlib.file_digest(source, "sha256").digest() != hashlib.file_digest(comparison, "sha256").digest():
                raise SystemExit("NAS and local checkpoint differ")
        source.seek(0)
    shutil.copyfileobj(source, sys.stdout.buffer)
