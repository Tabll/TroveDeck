import os
import pwd
import subprocess
import tarfile
from pathlib import Path


def stage_dir() -> Path:
    if custom := os.environ.get("KC_STAGE_DIR"):
        return Path(custom)
    user = os.environ.get("SUDO_USER")
    return Path(pwd.getpwnam(user).pw_dir) if user else Path.home()


staging = stage_dir()
for name in ["kc-application-amd64.tar", "kc-models-amd64.tar"]:
    result = subprocess.run(["docker", "load", "-i", str(staging / name)], capture_output=True)
    if result.returncode:
        raise RuntimeError("Project image load failed")
    print("Loaded", name, flush=True)
with tarfile.open(staging / "knowledgecenter-release.tar.gz") as source:
    source.extractall("/srv/knowledgecenter/app", filter="data")
print("Current application and configuration installed.")
