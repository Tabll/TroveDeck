"""Receive the already-generated login and vault recovery files after the user's approval.

Content travels over verified SSH into a mode-0600 archive and is never printed.
No server key is rotated or created by this operation.
"""

import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from uuid import uuid4

root = Path(__file__).resolve().parents[2]
destinations = {
    "initial-login.json": root / ".local/access/knowledgecenter-login.json",
    "vault-recovery.json": root / ".local/recovery/vault-recovery.json",
}
for path in destinations.values():
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    if path.exists() or path.is_symlink():
        raise SystemExit("Destination already exists; no material was overwritten.")
archive = root / ".local/recovery" / ("bootstrap-" + uuid4().hex + ".tar")
try:
    subprocess.run(
        [
            sys.executable,
            str(root / "tools/ops/remote.py"),
            str(root / "tools/ops/export_recovery.py"),
            "--sudo",
            "--output-file",
            str(archive),
        ],
        check=True,
    )
    with tarfile.open(archive) as source:
        members = source.getmembers()
        if {m.name for m in members} != set(destinations) or len(members) != 2:
            raise RuntimeError("Unexpected archive members")
        payloads = {}
        for member in members:
            if not member.isfile() or not 1 <= member.size <= 16384:
                raise RuntimeError("Invalid recovery payload")
            payload = source.extractfile(member).read()
            if not isinstance(json.loads(payload), dict):
                raise RuntimeError("Invalid recovery format")
            payloads[member.name] = payload
        for name, path in destinations.items():
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "wb") as output:
                output.write(payloads[name])
                output.flush()
                os.fsync(output.fileno())
            print("Saved protected file:", path.relative_to(root))
finally:
    archive.unlink(missing_ok=True)
