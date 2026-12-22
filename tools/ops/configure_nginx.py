import argparse
import datetime
import hashlib
import os
import pwd
import re
import shutil
import subprocess
import tarfile
from pathlib import Path


def stage_dir() -> Path:
    if custom := os.environ.get("KC_STAGE_DIR"):
        return Path(custom)
    user = os.environ.get("SUDO_USER")
    return Path(pwd.getpwnam(user).pw_dir) if user else Path.home()


parser = argparse.ArgumentParser(description="Validate, back up, and reload the project Nginx site config.")
parser.add_argument("--nginx-dir", type=Path, default=Path(os.environ.get("KC_NGINX_DIR") or (stage_dir() / "Nginx")))
parser.add_argument("--container", default=os.environ.get("KC_NGINX_CONTAINER", "nginx"))
parser.add_argument("--domain", default=os.environ.get("KC_PUBLIC_DOMAIN", ""))
args = parser.parse_args()

root = Path("/srv/knowledgecenter")
nginx_root = args.nginx_dir
directory = nginx_root / "conf.d"
destination = directory / "knowledgecenter.conf"
source = root / "app/deploy/nginx.conf"
source_text = source.read_text()
domain = args.domain.strip()
if not domain:
    match = re.search(r"^\s*server_name\s+([^;\s]+)\s*;", source_text, re.MULTILINE)
    domain = match.group(1) if match else ""
for file in directory.glob("*.conf"):
    if domain and file != destination and domain in file.read_text():
        raise SystemExit("Domain is already configured elsewhere; inspect before changing it.")
stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
backup = root / "private" / ("nginx-before-" + stamp + ".tar.gz")
with tarfile.open(backup, "w:gz") as output:
    output.add(directory, arcname="conf.d")
    main_conf = nginx_root / "nginx.conf"
    if main_conf.exists():
        output.add(main_conf, arcname="nginx.conf")
backup.chmod(0o600)
previous = destination.read_bytes() if destination.exists() else None
shutil.copyfile(source, destination)
destination.chmod(0o644)
tested = subprocess.run(["docker", "exec", args.container, "nginx", "-t"], capture_output=True)
if tested.returncode:
    if previous is None:
        destination.unlink()
    else:
        destination.write_bytes(previous)
    raise SystemExit("New configuration did not validate; previous file restored.")
subprocess.run(["docker", "exec", args.container, "nginx", "-s", "reload"], check=True)
print("Nginx configuration validated and reloaded. Backup:", str(backup))
print("New site SHA256:", hashlib.sha256(destination.read_bytes()).hexdigest())
