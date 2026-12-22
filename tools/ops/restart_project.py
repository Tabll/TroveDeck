"""Cold-start only the five KnowledgeCenter services; preserve all data, keys and other projects."""

import datetime
import json
import subprocess
import time
from pathlib import Path

root = Path("/srv/knowledgecenter")
compose = [
    "docker",
    "compose",
    "--env-file",
    str(root / "private/compose.env"),
    "-f",
    str(root / "app/deploy/compose.yml"),
]
services = ["kb-worker", "kb-service", "kb-models", "qdrant", "postgres"]
started = time.monotonic()
try:
    subprocess.run(compose + ["stop", *services], check=True)
finally:
    subprocess.run(
        compose + ["up", "-d", "--wait", "--wait-timeout", "240", "--no-build", "--pull", "never", *services],
        check=True,
    )
states = []
for service in services:
    row = json.loads(subprocess.check_output(["docker", "inspect", "knowledgecenter-" + service + "-1"]))[0]
    states.append(
        {
            "service": service,
            "state": row["State"]["Status"],
            "health": row["State"].get("Health", {}).get("Status"),
            "started_at": row["State"]["StartedAt"],
            "oom": row["State"]["OOMKilled"],
        }
    )
assert all(row["state"] == "running" and row["health"] in (None, "healthy") for row in states)
report = {
    "status": "success",
    "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "elapsed_seconds": round(time.monotonic() - started, 3),
    "services": states,
    "host_rebooted": False,
}
(root / "reports/project-restart.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report))
