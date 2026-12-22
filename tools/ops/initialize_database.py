"""Run only after project images have been loaded and private keys prepared."""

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


def run(args, **kwargs):
    result = subprocess.run(args, capture_output=True, **kwargs)
    if result.returncode:
        # CLI errors may contain SQL or environment values. Keep them out of shared output.
        raise RuntimeError("Operation failed: " + args[0] + " returncode=" + str(result.returncode))
    return result.stdout


run(compose + ["up", "-d", "--no-build", "--pull", "never", "postgres", "qdrant"])
for _ in range(30):
    result = subprocess.run(
        [
            "docker",
            "exec",
            "knowledgecenter-postgres-1",
            "pg_isready",
            "-U",
            "kc_owner",
            "-d",
            "knowledgecenter",
        ],
        capture_output=True,
    )
    if result.returncode == 0:
        break
    time.sleep(1)
else:
    raise RuntimeError("Project PostgreSQL not ready")
admin = str(root / "private/admin-database-url") + ":/run/secrets/database-url:ro"
run(compose + ["run", "--rm", "--no-deps", "-v", admin, "kb-service", "alembic", "upgrade", "head"])
app_password = (root / "private/app-password").read_text().strip()
vault_password = (root / "private/vault-password").read_text().strip()
sql = f"""
DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='kc_app') THEN CREATE ROLE kc_app LOGIN PASSWORD '{app_password}'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='kc_vault') THEN CREATE ROLE kc_vault LOGIN PASSWORD '{vault_password}'; END IF;
END $$;
REVOKE ALL ON DATABASE knowledgecenter FROM PUBLIC;
GRANT CONNECT ON DATABASE knowledgecenter TO kc_app,kc_vault;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO kc_app,kc_vault;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_app;
GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO kc_app;
ALTER DEFAULT PRIVILEGES FOR ROLE kc_owner IN SCHEMA public GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO kc_app;
REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_app;
GRANT USAGE ON SCHEMA vault TO kc_vault;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_vault;
GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_vault;
ALTER DEFAULT PRIVILEGES FOR ROLE kc_owner IN SCHEMA vault GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO kc_vault;
"""
run(
    [
        "docker",
        "exec",
        "-i",
        "knowledgecenter-postgres-1",
        "psql",
        "-U",
        "kc_owner",
        "-d",
        "knowledgecenter",
        "-v",
        "ON_ERROR_STOP=1",
    ],
    input=sql.encode(),
)
script = r"""
import json
from pathlib import Path
from sqlalchemy import select
from knowledgecenter.cli import create_user
from knowledgecenter.db import transaction
from knowledgecenter.models import User,Vault
from knowledgecenter.vault import initialize
credentials=json.loads(Path('/bootstrap/login.json').read_text())
with transaction() as db:
    user=db.scalar(select(User).where(User.username==credentials['username']))
owner=user.id if user else create_user(credentials['username'],credentials['password'])
with transaction(vault=True) as db:
    if not db.scalar(select(Vault.id).where(Vault.owner_id==owner)):
        initialize(db,owner,'/recovery/vault-recovery.json')
print('Owner account and automatic-unlock vault initialized.')
"""
run(
    compose
    + [
        "run",
        "--rm",
        "--no-deps",
        "-v",
        str(root / "private/initial-login.json") + ":/bootstrap/login.json:ro",
        "-v",
        str(root / "private/recovery") + ":/recovery",
        "kb-service",
        "python",
        "-c",
        script,
    ]
)
print("PostgreSQL, dedicated roles, owner account and vault initialized.")
