"""Install only KnowledgeCenter CIFS mount units; application cutover is separate."""

import datetime as dt
import json
import os
import socket
import subprocess
from pathlib import Path
from uuid import uuid4

ROOT = Path('/srv/knowledgecenter')
UNITS = Path('/etc/systemd/system')
MARKER = '.kb-storage-id'


def main():
    os.umask(0o077)
    credential = ROOT / 'private/nas-smb.credentials'
    if credential.is_symlink() or not credential.is_file() or credential.stat().st_mode & 0o077:
        raise SystemExit('Missing or unrestricted NAS credential.')
    metadata_path = ROOT / 'private/nas-storage.json'
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text())
    else:
        metadata = {'host': 'nas', 'address_observed': socket.gethostbyname('nas'),
                    'source_identity': str(uuid4()), 'backup_identity': str(uuid4()),
                    'created_at': dt.datetime.now(dt.UTC).isoformat()}
        with metadata_path.open('x') as output:
            json.dump(metadata, output, indent=2)
    (ROOT / 'nas').mkdir(mode=0o755, exist_ok=True)
    created = []
    for name, share, uid, mode in [('source', 'knowledge/inbox', 10001, '0750'),
                                   ('backup', 'knowledge-backup', 0, '0700')]:
        mountpoint = ROOT / 'nas' / name
        if mountpoint.is_symlink():
            raise SystemExit('Refusing symlink mountpoint.')
        if not os.path.ismount(mountpoint):
            mountpoint.mkdir(mode=0o000, exist_ok=True)
            if any(mountpoint.iterdir()):
                raise SystemExit('Unmounted target must be empty; existing content preserved.')
            os.chown(mountpoint, 0, 0)
            mountpoint.chmod(0o000)
        options = ','.join([
            'vers=3.1.1', 'seal', 'credentials=' + str(credential), '_netdev',
            'nosuid', 'nodev', 'noexec', 'nounix', 'soft', 'echo_interval=15',
            'cache=none', 'actimeo=0', 'uid=' + str(uid), 'gid=' + str(uid),
            'forceuid', 'forcegid', 'file_mode=' + ('0640' if uid else '0600'),
            'dir_mode=' + mode,
        ])
        unit_name = 'srv-knowledgecenter-nas-' + name + '.mount'
        contents = (
            '[Unit]\nDescription=KnowledgeCenter NAS ' + name + '\n'
            'Wants=network-online.target\nAfter=network-online.target\n\n'
            '[Mount]\nWhat=//nas/' + share + '\nWhere=' + str(mountpoint) + '\n'
            'Type=cifs\nOptions=' + options + '\nTimeoutSec=30\nDirectoryMode=0000\n\n'
            '[Install]\nWantedBy=multi-user.target\n'
        )
        target = UNITS / unit_name
        if target.exists() and target.read_text() != contents:
            raise SystemExit('Existing mount unit differs; preserved for review.')
        target.write_text(contents)
        target.chmod(0o644)
        created.append(unit_name)
    subprocess.run(['systemctl', 'daemon-reload'], check=True)
    for unit in created:
        subprocess.run(['systemctl', 'enable', '--now', unit], check=True)
    mounts = []
    for name in ('source', 'backup'):
        root = ROOT / 'nas' / name
        details = json.loads(subprocess.check_output(
            ['findmnt', '-J', '-M', str(root), '-o', 'TARGET,SOURCE,FSTYPE,OPTIONS'], text=True,
        ))['filesystems'][0]
        if details['fstype'] != 'cifs' or 'seal' not in details['options'].split(','):
            raise SystemExit('Expected an encrypted CIFS mount.')
        marker = root / MARKER
        identity = metadata[name + '_identity']
        if marker.exists():
            if marker.is_symlink() or marker.read_text().strip() != identity:
                raise SystemExit('NAS storage identity mismatch; existing marker preserved.')
        else:
            with marker.open('x') as output:
                output.write(identity + '\n')
                output.flush()
                os.fsync(output.fileno())
        if marker.read_text().strip() != identity:
            raise SystemExit('NAS marker readback failed.')
        # The option string contains only a credential path, never its contents.
        mounts.append(details)
    report = {'mounted_at': dt.datetime.now(dt.UTC).isoformat(), 'mounts': mounts,
              'production_cutover': False, 'metadata_path': str(metadata_path)}
    (ROOT / 'reports/nas-mount-verification.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
