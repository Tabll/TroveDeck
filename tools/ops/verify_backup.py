"""Read back the latest successful full checkpoint at its independent destination."""

import fcntl
import importlib.util
import json
from pathlib import Path

root = Path("/srv/knowledgecenter")
lock = (root / "private/backup.lock").open("a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
spec = importlib.util.spec_from_file_location("host_backup", root / "app/deploy/backup.py")
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)
status = json.loads((root / "backups/status.json").read_text())
assert status["status"] == "success" and status["kind"] == "full"
result = backup.runner("verify", "--job-id", status["job_id"])
if result["destination"]["mode"] == "nas":
    from knowledgecenter.backup_copy import digest
    from knowledgecenter.storage_guard import require_nas_mount
    config = backup.storage_configuration()
    remote = Path(config["KB_NAS_BACKUP_DIRECTORY"])
    require_nas_mount(remote, config["KB_NAS_BACKUP_STORAGE_ID"])
    target = remote / result["filename"]
    assert not target.is_symlink() and digest(target) == result["sha256"]
report = {**result, "job_id": status["job_id"], "status": "success", "completed_at": status["completed_at"]}
(root / "reports/backup-verification.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report))
