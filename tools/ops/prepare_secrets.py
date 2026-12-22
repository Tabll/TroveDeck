"""Create unique deployment credentials. Output contains paths/status only."""

import base64
import json
import os
import secrets
from pathlib import Path
from uuid import uuid4

root = Path("/srv/knowledgecenter")
private = root / "private"


def save(name, value, uid=10001):
    path = private / name
    if not path.exists():
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.chown(path, uid, uid)
    return path.read_text().strip()


password = save("postgres-password", secrets.token_hex(32), 0)
app_password = save("app-password", secrets.token_hex(32), 0)
vault_password = save("vault-password", secrets.token_hex(32), 0)
for name, role, secret in [
    ("admin-database-url", "kc_owner", password),
    ("service-database-url", "kc_app", app_password),
    ("vault-database-url", "kc_vault", vault_password),
]:
    save(name, "postgresql+psycopg://" + role + ":" + secret + "@postgres:5432/knowledgecenter")
save(
    "vault-machine.json",
    json.dumps(
        {
            "format_version": 1,
            "machine_key_id": str(uuid4()),
            "key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        }
    ),
)
save("worker-token", secrets.token_urlsafe(48))
public_base_url = os.environ.get("KB_PUBLIC_BASE_URL", "https://kb.example.com").rstrip("/")
save(
    "initial-login.json",
    json.dumps(
        {"username": "admin", "password": secrets.token_urlsafe(24), "url": f"{public_base_url}/app/"},
        indent=2,
    ),
)
for folder in ["source", "backups", "private/recovery"]:
    path = root / folder
    path.mkdir(parents=True, exist_ok=True, mode=0o750)
    os.chown(path, 10001, 10001)
    path.chmod(0o700 if folder == "private/recovery" else 0o750)
print("Project credentials prepared; no values printed.")
