"""Run one complete NAS checkpoint and preserve its non-secret verification metadata."""

import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path

root = Path("/srv/knowledgecenter")
if "KB_STORAGE_MODE=nas" not in (root / "private/compose.env").read_text().splitlines():
    raise RuntimeError("NAS cutover must finish first")
subprocess.run(["python3", str(root / "app/deploy/backup.py"), "--full"], check=True)
state = json.loads((root / "backups/status.json").read_text())
if state.get("status") != "success" or state.get("kind") != "full" or state.get("nas_copy", {}).get("status") != "success":
    raise RuntimeError("Complete NAS checkpoint required")
filename = "full-" + state["checkpoint_id"] + ".kcb"
digests = []
for folder in ("backups", "nas/backup"):
    with (root / folder / filename).open("rb") as stream:
        digests.append(hashlib.file_digest(stream, "sha256").hexdigest())
if digests[0] != digests[1]:
    raise RuntimeError("NAS readback mismatch")
report = {"completed_at": dt.datetime.now(dt.UTC).isoformat(), "status": "success",
          "filename": filename, "sha256": digests[0], "checkpoint": state,
          "local_and_nas_identical": True}
(root / "reports/nas-backup-verification.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report, indent=2))
