"""Summarize only non-secret NAS and project runtime evidence."""

import datetime as dt
import json
import subprocess
from pathlib import Path

ROOT = Path("/srv/knowledgecenter")
report = {"observed_at": dt.datetime.now(dt.UTC).isoformat(), "evidence": {}, "containers": []}
for filename in ("nas-cutover.json", "nas-mount-verification.json", "nas-runtime-verification.json", "nas-backup-verification.json"):
    path = ROOT / "reports" / filename
    if path.is_file():
        report["evidence"][filename] = json.loads(path.read_text())
report["backup"] = json.loads((ROOT / "backups/status.json").read_text())
for service in ("kb-service", "kb-worker", "kb-models", "postgres", "qdrant"):
    item = json.loads(subprocess.check_output(["docker", "inspect", "knowledgecenter-" + service + "-1"]))[0]
    report["containers"].append({"service": service, "image": item["Image"], "status": item["State"]["Status"],
                                 "health": item["State"].get("Health", {}).get("Status"),
                                 "storage": [{"source": m["Source"], "target": m["Destination"], "writable": m["RW"]}
                                             for m in item["Mounts"] if m["Destination"] in
                                             ("/data/source", "/data/backups", "/qdrant/storage", "/var/lib/postgresql/data")]})
report["nas_backup_count"] = len(list((ROOT / "nas/backup").glob("*.kcb")))
report["cryptography_version"] = subprocess.check_output([
    "docker", "exec", "knowledgecenter-kb-service-1", "python", "-c",
    "from importlib.metadata import version; print(version('cryptography'))"], text=True).strip()
report["credential_mode"] = oct((ROOT / "private/nas-smb.credentials").stat().st_mode & 0o777)
report["units"] = {unit: subprocess.check_output(["systemctl", "show", unit, "--property=ActiveState,SubState,UnitFileState,Result"], text=True)
                   for unit in ("knowledgecenter-nas.service", "knowledgecenter-backup.timer")}
print(json.dumps(report, indent=2))
