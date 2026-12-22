"""Send the approved NAS credential through SSH stdin; never include it in argv/logs."""

import json
import shlex
import stat
import subprocess
from pathlib import Path

RECEIVER = r'''
import os, sys
from pathlib import Path
data = sys.stdin.buffer.read(16384)
lines = data.decode('utf-8').splitlines()
if len(lines) != 2 or lines[0] != 'username=kb-service' or not lines[1].startswith('password='):
    raise SystemExit('Invalid credential input; no file written.')
target = Path('/srv/knowledgecenter/private/nas-smb.credentials')
if target.exists():
    if target.is_symlink() or target.read_bytes() != data:
        raise SystemExit('Existing credential differs; preserved unchanged.')
else:
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
target.chmod(0o600)
os.chown(target, 0, 0)
print('NAS credential installed for root only, mode 0600; no secret printed.')
'''


def main():
    root = Path(__file__).resolve().parents[2]
    source = root / '.local/access/nas/kb-service.credentials'
    if source.is_symlink() or stat.S_IMODE(source.stat().st_mode) != 0o600:
        raise SystemExit('Local credential must be a regular restricted file.')
    profiles = json.loads((root / '.local/access/servers.json').read_text())
    profile = next(item for item in profiles['servers'] if item['ssh_alias'] == 'kc-local')
    command = "sudo -S -p '' python3 -c " + shlex.quote(RECEIVER)
    result = subprocess.run(
        ['ssh', '-F', str(root / '.local/access/ssh_config'), 'kc-local', command],
        input=(profile['password'] + '\n').encode() + source.read_bytes(),
        check=False,
    )
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
