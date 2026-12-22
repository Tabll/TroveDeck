"""Binary stdout only. Export one named encrypted checkpoint and synthetic acceptance IDs."""

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("filename")
args = parser.parse_args()
if not re.fullmatch(r"full-\d{8}T\d{6}Z-[a-f0-9]{8}\.kcb", args.filename):
    raise SystemExit("Expected an exact full checkpoint filename")
root = Path("/srv/knowledgecenter")
checkpoint = root / "backups" / args.filename
if checkpoint.is_symlink() or not checkpoint.is_file():
    raise SystemExit("Checkpoint is not a regular file")
state = root / "reports/acceptance/state.json"
if not json.loads(state.read_text()).get("client_revoked_at"):
    raise SystemExit("MCP acceptance must finish and revoke its token first")
with checkpoint.open("rb") as source:
    metadata = {
        "filename": args.filename,
        "sha256": hashlib.file_digest(source, "sha256").hexdigest(),
        "bytes": checkpoint.stat().st_size,
    }
payload = json.dumps(metadata).encode()
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as output:
    output.add(checkpoint, arcname="checkpoint.kcb", recursive=False)
    output.add(state, arcname="acceptance-state.json", recursive=False)
    member = tarfile.TarInfo("transfer.json")
    member.size, member.mode = len(payload), 0o600
    output.addfile(member, io.BytesIO(payload))
