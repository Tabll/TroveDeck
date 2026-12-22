"""Install and exercise this project's reviewed hourly backup service and timer."""

import datetime
import json
import subprocess
from pathlib import Path

root = Path("/srv/knowledgecenter")
for unit in ("knowledgecenter-backup.service", "knowledgecenter-backup.timer"):
    subprocess.run(
        ["install", "-m", "0644", str(root / "app/deploy" / unit), str(Path("/etc/systemd/system") / unit)],
        check=True,
    )
subprocess.run(["systemctl", "daemon-reload"], check=True)
subprocess.run(["systemctl", "enable", "--now", "knowledgecenter-backup.timer"], check=True)
subprocess.run(["systemctl", "start", "knowledgecenter-backup.service"], check=True)
status = json.loads((root / "backups/status.json").read_text())
assert status["status"] == "success"
properties = subprocess.check_output(
    [
        "systemctl",
        "show",
        "knowledgecenter-backup.timer",
        "-p",
        "ActiveState",
        "-p",
        "UnitFileState",
        "-p",
        "NextElapseUSecRealtime",
        "-p",
        "LastTriggerUSec",
    ],
    text=True,
)
service = subprocess.check_output(
    ["systemctl", "show", "knowledgecenter-backup.service", "-p", "Result", "-p", "ExecMainStatus"],
    text=True,
)
assert "ActiveState=active" in properties and "UnitFileState=enabled" in properties
assert "Result=success" in service and "ExecMainStatus=0" in service
report = {
    "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "timer": dict(line.split("=", 1) for line in properties.splitlines()),
    "service": dict(line.split("=", 1) for line in service.splitlines()),
    "latest_backup": status,
}
(root / "reports/backup-timer.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report))
