"""Binary stdout only: use remote.py --output-file, never print this archive."""

import sys
import tarfile
from pathlib import Path

root = Path("/srv/knowledgecenter/private")
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as output:
    output.add(root / "initial-login.json", arcname="initial-login.json")
    output.add(root / "recovery/vault-recovery.json", arcname="vault-recovery.json")
