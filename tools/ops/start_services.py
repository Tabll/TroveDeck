import json
import subprocess
from pathlib import Path

root = Path("/srv/knowledgecenter")
cmd = [
    "docker",
    "compose",
    "--env-file",
    str(root / "private/compose.env"),
    "-f",
    str(root / "app/deploy/compose.yml"),
]
result = subprocess.run(cmd + ["up", "-d", "--no-build", "--pull", "never"], capture_output=True)
if result.returncode:
    print(result.stderr.decode()[-2500:])
    raise SystemExit(result.returncode)
for name in ["postgres", "qdrant", "kb-service", "kb-worker", "kb-models"]:
    info = json.loads(subprocess.check_output(["docker", "inspect", "knowledgecenter-" + name + "-1"]))[0]
    print(
        json.dumps(
            {
                "service": name,
                "status": info["State"]["Status"],
                "health": info["State"].get("Health", {}).get("Status"),
                "image": info["Image"],
            }
        )
    )
