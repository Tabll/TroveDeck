"""Fail closed when an expected CIFS mount or its identity is unavailable.

This module uses only the standard library so the host backup job can share it.
"""

import os
import re
from pathlib import Path

STORAGE_MARKER = '.kb-storage-id'


class StorageOffline(OSError):
    pass


def require_nas_mount(root: Path, identity: str, mountinfo: Path = Path('/proc/self/mountinfo')) -> None:
    """Require an actual CIFS mount at root, not an unmounted local directory."""
    if not identity:
        raise StorageOffline('nas_identity_missing')
    location = os.path.abspath(root)
    try:
        if root.is_symlink():
            raise StorageOffline('nas_symlink_root')
        mounts = []
        for line in mountinfo.read_text().splitlines():
            left, separator, right = line.partition(' - ')
            fields = left.split()
            if not separator or len(fields) < 6:
                continue
            path = re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), fields[4])
            if path == location:
                mounts.append(right.split()[0])
        if not mounts or mounts[-1] != 'cifs':
            raise StorageOffline('nas_mount_missing')
        marker = root / STORAGE_MARKER
        if marker.is_symlink() or not marker.is_file() or marker.read_text().strip() != identity:
            raise StorageOffline('nas_identity_mismatch')
    except (OSError, ValueError, IndexError) as error:
        raise StorageOffline('nas_source_unavailable') from error
