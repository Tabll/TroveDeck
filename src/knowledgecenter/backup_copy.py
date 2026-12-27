"""Publish only completed encrypted checkpoints to the independently mounted NAS."""

import hashlib
import os
import re
import shutil
import stat
from pathlib import Path
from uuid import uuid4

from .storage_guard import require_nas_mount

CHECKPOINT_NAME = re.compile(r'(database|full)-\d{8}T\d{6}Z-[a-f0-9]{8}\.kcb')


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def publish_checkpoints(local: Path, remote: Path, identity: str) -> dict:
    require_nas_mount(remote, identity)
    copied = verified = 0
    for source in sorted(local.glob('*.kcb')):
        if not CHECKPOINT_NAME.fullmatch(source.name) or source.is_symlink() or not source.is_file():
            raise OSError('unexpected_checkpoint_file')
        if source.lstat().st_nlink != 1:
            raise OSError('unexpected_checkpoint_link')
        with source.open('rb') as stream:
            if stream.read(4) != b'KCB1':
                raise OSError('invalid_checkpoint_header')
        target = remote / source.name
        checksum = digest(source)
        if target.is_symlink() or (target.exists() and (
            not stat.S_ISREG(target.lstat().st_mode) or target.lstat().st_nlink != 1
        )):
            raise OSError('unsafe_backup_target')
        if target.exists():
            if digest(target) != checksum:
                raise OSError('existing_backup_checksum_mismatch')
            verified += 1
            continue
        temporary = remote / ('.' + source.name + '.' + uuid4().hex + '.partial')
        try:
            with source.open('rb') as incoming, temporary.open('xb') as output:
                shutil.copyfileobj(incoming, output, length=1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
            if digest(temporary) != checksum:
                raise OSError('backup_copy_checksum_mismatch')
            require_nas_mount(remote, identity)
            temporary.replace(target)
            if digest(target) != checksum:
                raise OSError('published_backup_checksum_mismatch')
            copied += 1
        finally:
            temporary.unlink(missing_ok=True)
    require_nas_mount(remote, identity)
    # Publication never deletes. The locked host runs opted-in retention after the job commits.
    return {'status': 'success', 'copied': copied, 'verified': verified}
