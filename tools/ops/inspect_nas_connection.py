"""Read-only project storage preflight; never report credentials or document names."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path


def run(*args: str) -> str:
    result = subprocess.run(args, capture_output=True, text=True, check=False, timeout=30)
    return result.stdout.strip() if result.returncode == 0 else f"exit={result.returncode}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host",
        action="append",
        dest="hosts",
        help="NAS hostname or IP to probe over SMB TCP 445 (repeatable; defaults to KC_NAS_HOSTS or 'nas').",
    )
    args = parser.parse_args()
    env_hosts = [item.strip() for item in os.environ.get("KC_NAS_HOSTS", "").split(",") if item.strip()]
    hosts = args.hosts or env_hosts or ["nas"]
    root = Path('/srv/knowledgecenter')
    source = root / 'source'
    files = [item for item in source.rglob('*') if item.is_file() and not item.is_symlink()]
    tcp = {}
    for host in hosts:
        try:
            address = socket.gethostbyname(host)
            with socket.create_connection((address, 445), timeout=4):
                tcp[host] = {'address': address, 'smb': 'reachable'}
        except OSError as exc:
            tcp[host] = {'smb': type(exc).__name__}
    report = {
        'hostname': socket.gethostname(),
        'tools': {name: shutil.which(name) for name in ('mount.cifs', 'smbclient', 'rsync')},
        'network': tcp,
        'source_files': len(files),
        'source_bytes': sum(item.stat().st_size for item in files),
        'source_uid': source.stat().st_uid,
        'source_gid': source.stat().st_gid,
        'source_mount': run('findmnt', '-T', str(source), '-n', '-o', 'TARGET,SOURCE,FSTYPE'),
        'disk_free_bytes': shutil.disk_usage(root).free,
        'containers': [],
    }
    ids = run('docker', 'ps', '-aq', '--filter', 'label=com.docker.compose.project=knowledgecenter').splitlines()
    for identifier in ids:
        if not identifier or identifier.startswith('exit='):
            continue
        data = json.loads(run('docker', 'inspect', identifier))[0]
        report['containers'].append({
            'service': data['Config']['Labels']['com.docker.compose.service'],
            'user': data['Config']['User'],
            'image_id': data['Image'],
            'status': data['State']['Status'],
            'health': data['State'].get('Health', {}).get('Status'),
            'storage_mode': [value for value in data['Config'].get('Env', []) if value.startswith('KB_STORAGE_MODE=')],
            'data_mounts': [
                {key: mount.get(key) for key in ('Source', 'Destination', 'Type', 'RW')}
                for mount in data['Mounts']
                if mount['Destination'] in ('/data/source', '/data/backups', '/qdrant/storage', '/var/lib/postgresql/data')
            ],
        })
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
