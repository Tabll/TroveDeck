import json
import subprocess

for name in ["postgres", "qdrant", "kb-service", "kb-worker", "kb-models"]:
    container = "knowledgecenter-" + name + "-1"
    result = subprocess.run(["docker", "inspect", container], capture_output=True)
    if result.returncode:
        continue
    info = json.loads(result.stdout)[0]
    print(
        json.dumps(
            {
                "service": name,
                "status": info["State"]["Status"],
                "health": info["State"].get("Health", {}).get("Status"),
                "restart_count": info["RestartCount"],
                "oom": info["State"]["OOMKilled"],
            }
        )
    )
    if name in ["kb-models", "kb-worker"]:
        log = subprocess.run(["docker", "logs", "--tail", "8", container], capture_output=True)
        print((log.stdout + log.stderr).decode()[-1800:])
subprocess.run(
    [
        "docker",
        "stats",
        "--no-stream",
        "--format",
        "{{.Name}} CPU={{.CPUPerc}} Memory={{.MemUsage}}",
        "knowledgecenter-kb-service-1",
        "knowledgecenter-kb-worker-1",
        "knowledgecenter-kb-models-1",
        "knowledgecenter-postgres-1",
        "knowledgecenter-qdrant-1",
    ],
    check=True,
)
