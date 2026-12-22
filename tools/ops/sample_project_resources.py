"""Read only: sample this project's container resource usage during a bounded operation."""

import argparse
import datetime
import json
import subprocess
import time
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--seconds", type=int, default=90)
args = parser.parse_args()
if not 5 <= args.seconds <= 300:
    raise SystemExit("Sampling duration must be 5–300 seconds")
names = [
    "knowledgecenter-" + name + "-1"
    for name in ("kb-service", "kb-worker", "kb-models", "postgres", "qdrant")
]
samples = []
started = time.monotonic()
while time.monotonic() - started < args.seconds:
    result = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", *names],
        capture_output=True,
        text=True,
        timeout=10,
    )
    mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    samples.append(
        {
            "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "host_available_gib": round(int(mem["MemAvailable"].split()[0]) / 2**20, 3),
            "containers": [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")],
            "memory_pressure": Path("/proc/pressure/memory").read_text().strip(),
            "io_pressure": Path("/proc/pressure/io").read_text().strip(),
        }
    )
    time.sleep(1)
print(json.dumps({"duration_seconds": round(time.monotonic() - started, 3), "samples": samples}))
