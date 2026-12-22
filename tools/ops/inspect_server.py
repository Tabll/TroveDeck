"""Read-only inventory: print only infrastructure fields needed for this deployment."""

import argparse
import json
import os
import subprocess
from pathlib import Path


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--nginx-container", default=os.environ.get("KC_NGINX_CONTAINER", ""))
args = parser.parse_args()


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    return {"code": result.returncode, "out": result.stdout, "err": result.stderr}


print(
    json.dumps(
        {
            "docker": command("docker", "version", "--format", "{{.Server.Version}}"),
            "compose": command("docker", "compose", "version"),
            "mounts": command("findmnt", "-t", "cifs,nfs", "-o", "TARGET,SOURCE,FSTYPE"),
            "pressure": {name: Path("/proc/pressure", name).read_text() for name in ["cpu", "memory", "io"]},
        },
        ensure_ascii=False,
    )
)
if args.nginx_container:
    containers = json.loads(subprocess.check_output(["docker", "inspect", args.nginx_container]))
    for container in containers:
        print(
            json.dumps(
                {
                    "name": container["Name"],
                    "network_mode": container["HostConfig"]["NetworkMode"],
                    "mounts": [
                        {k: m.get(k) for k in ["Source", "Destination", "Mode", "RW"]}
                        for m in container["Mounts"]
                    ],
                    "ports": container["NetworkSettings"]["Ports"],
                    "networks": list(container["NetworkSettings"]["Networks"]),
                },
                ensure_ascii=False,
            )
        )
    print(
        json.dumps(
            {
                "nginx_test": command("docker", "exec", args.nginx_container, "nginx", "-t"),
                "nginx_files": command(
                    "docker", "exec", args.nginx_container, "find", "/etc/nginx", "-maxdepth", "3", "-type", "f"
                ),
            },
            ensure_ascii=False,
        )
    )
print(
    json.dumps(
        {
            "recent_kernel": command(
                "journalctl",
                "-k",
                "--since",
                "today",
                "--grep=soft lockup|rcu.*stall|Out of memory",
                "--no-pager",
                "-n",
                "20",
            )
        },
        ensure_ascii=False,
    )
)
