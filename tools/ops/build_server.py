"""Extract this project's reviewed bundle and build its three images."""

import os
import pwd
import secrets
import subprocess
import tarfile
from pathlib import Path


def stage_dir() -> Path:
    if custom := os.environ.get("KC_STAGE_DIR"):
        return Path(custom)
    user = os.environ.get("SUDO_USER")
    return Path(pwd.getpwnam(user).pw_dir) if user else Path.home()


root = Path("/srv/knowledgecenter")
with tarfile.open(stage_dir() / "knowledgecenter-release.tar.gz") as archive:
    archive.extractall(root / "app", filter="data")
key = root / "private/qdrant-key"
if not key.exists():
    key.write_text(secrets.token_hex(32))
    key.chmod(0o600)
    os.chown(key, 10001, 10001)
compose_env = root / "private/compose.env"
if not compose_env.exists():
    compose_env.write_text("QDRANT_API_KEY=" + key.read_text().strip() + "\n")
    compose_env.chmod(0o600)
script = root / "build.sh"
script.write_text(
    "set -eu\ncd /srv/knowledgecenter/app\ndocker compose --env-file /srv/knowledgecenter/private/compose.env -f deploy/compose.yml build --parallel\ndocker compose --env-file /srv/knowledgecenter/private/compose.env -f deploy/compose.yml pull postgres qdrant\necho BUILD_COMPLETE\n"
)
with (root / "reports/build.log").open("a") as log:
    process = subprocess.Popen(["sh", str(script)], stdout=log, stderr=log, start_new_session=True)
print("Build started PID:", process.pid)
