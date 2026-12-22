"""Disposable SMB probes: project root is read-only, inbox and backups are writable."""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4


def smb(share, command):
    result = subprocess.run(
        ['smbclient', '//nas/' + share, '-A', '/srv/knowledgecenter/private/nas-smb.credentials',
         '--client-protection=encrypt', '--option=client min protocol=SMB3', '-c', command],
        capture_output=True, text=True, timeout=30,
    )
    errors = sorted(set(re.findall(r'NT_STATUS_[A-Z_]+', result.stdout + result.stderr)))
    return result.returncode == 0 and not errors, errors


def main():
    token = '.kc-nas-probe-' + uuid4().hex
    report = {}
    with tempfile.TemporaryDirectory(prefix='nas-probe-', dir='/srv/knowledgecenter/private') as folder:
        source = Path(folder) / 'synthetic.txt'
        source.write_text('KnowledgeCenter disposable NAS verification ' + token)
        ok, errors = smb('knowledge', f'put {source} {token}.txt')
        report['original_root_write_denied'] = not ok and bool(
            {'NT_STATUS_ACCESS_DENIED', 'NT_STATUS_MEDIA_WRITE_PROTECTED'} & set(errors)
        )
        if ok:
            smb('knowledge', f'del {token}.txt')
        for name, share, parent in [('inbox', 'knowledge', 'inbox/'), ('backup', 'knowledge-backup', '')]:
            remote = parent + token
            ok, errors = smb(share, f'mkdir {remote}')
            if not ok:
                report[name] = {'passed': False, 'step': 'mkdir', 'errors': errors}
                continue
            try:
                downloaded = Path(folder) / (name + '.txt')
                ok, errors = smb(share, f'put {source} {remote}/pending; rename {remote}/pending {remote}/verified; get {remote}/verified {downloaded}')
                passed = ok and downloaded.exists() and hashlib.sha256(downloaded.read_bytes()).digest() == hashlib.sha256(source.read_bytes()).digest()
                report[name] = {'passed': passed, 'step': 'write_rename_readback', 'errors': errors}
            finally:
                smb(share, f'del {remote}/verified')
                smb(share, f'del {remote}/pending')
                cleaned, errors = smb(share, f'rmdir {remote}')
                report[name]['cleanup_passed'] = cleaned
                if not cleaned:
                    report[name]['cleanup_errors'] = errors
    destination = Path('/srv/knowledgecenter/reports/nas-write-verification.json')
    destination.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report['original_root_write_denied'] and all(
        report[name].get('passed') and report[name].get('cleanup_passed') for name in ('inbox', 'backup')
    ) else 1)


if __name__ == '__main__':
    main()
