"""NAS failure tests also run with unittest without touching the preview database."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from knowledgecenter.backup_copy import publish_checkpoints
from knowledgecenter.storage_guard import STORAGE_MARKER, StorageOffline, require_nas_mount

IDENTITY = '00000000-0000-4000-8000-000000000001'
CHECKPOINT = 'database-20261012T120000Z-abcdef12.kcb'


class NasMountTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'source with spaces'
        self.root.mkdir()
        (self.root / STORAGE_MARKER).write_text(IDENTITY)
        self.mountinfo = Path(self.temporary.name) / 'mountinfo'

    def mount(self, filesystem='cifs'):
        location = str(self.root).replace(' ', '\\040')
        self.mountinfo.write_text(f'24 1 0:29 /inbox {location} rw - {filesystem} //nas/knowledge rw\n')

    def test_accepts_matching_cifs_mount_and_marker(self):
        self.mount()
        require_nas_mount(self.root, IDENTITY, self.mountinfo)

    def test_local_fallback_with_copied_marker_is_rejected(self):
        self.mount('ext4')
        with self.assertRaises(StorageOffline):
            require_nas_mount(self.root, IDENTITY, self.mountinfo)

    def test_parent_mount_does_not_make_subdirectory_a_mountpoint(self):
        self.mountinfo.write_text('24 1 0:29 / / rw - cifs //nas/knowledge rw\n')
        with self.assertRaises(StorageOffline):
            require_nas_mount(self.root, IDENTITY, self.mountinfo)

    def test_missing_mismatched_and_symlink_markers_are_rejected(self):
        self.mount()
        marker = self.root / STORAGE_MARKER
        marker.unlink()
        with self.assertRaises(StorageOffline):
            require_nas_mount(self.root, IDENTITY, self.mountinfo)
        marker.write_text('different-storage')
        with self.assertRaises(StorageOffline):
            require_nas_mount(self.root, IDENTITY, self.mountinfo)
        marker.unlink()
        outside = self.root.parent / 'outside-marker'
        outside.write_text(IDENTITY)
        marker.symlink_to(outside)
        with self.assertRaises(StorageOffline):
            require_nas_mount(self.root, IDENTITY, self.mountinfo)

    def test_local_overmount_is_rejected(self):
        self.mount()
        with self.mountinfo.open('a') as stream:
            location = str(self.root).replace(' ', '\\040')
            stream.write(f'25 1 0:30 / {location} rw - ext4 /dev/local rw\n')
        with self.assertRaises(StorageOffline):
            require_nas_mount(self.root, IDENTITY, self.mountinfo)


class BackupCopyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.local, self.remote = base / 'local', base / 'remote'
        self.local.mkdir()
        self.remote.mkdir()
        self.checkpoint = self.local / CHECKPOINT
        self.checkpoint.write_bytes(b'KCB1-synthetic-test-checkpoint')

    @patch('knowledgecenter.backup_copy.require_nas_mount')
    def test_readback_and_idempotent_retry(self, guard):
        result = publish_checkpoints(self.local, self.remote, IDENTITY)
        self.assertEqual(result, {'status': 'success', 'copied': 1, 'verified': 0})
        self.assertEqual((self.remote / CHECKPOINT).read_bytes(), self.checkpoint.read_bytes())
        self.assertEqual(publish_checkpoints(self.local, self.remote, IDENTITY)['verified'], 1)
        self.assertGreaterEqual(guard.call_count, 5)
        self.assertEqual([path.name for path in self.remote.iterdir()], [CHECKPOINT])

    @patch('knowledgecenter.backup_copy.require_nas_mount')
    def test_existing_different_backup_is_preserved(self, guard):
        target = self.remote / CHECKPOINT
        target.write_bytes(b'existing-unknown-content')
        with self.assertRaisesRegex(OSError, 'existing_backup_checksum_mismatch'):
            publish_checkpoints(self.local, self.remote, IDENTITY)
        self.assertEqual(target.read_bytes(), b'existing-unknown-content')
        self.assertTrue(self.checkpoint.exists())

    @patch('knowledgecenter.backup_copy.require_nas_mount', side_effect=StorageOffline('offline'))
    def test_offline_destination_leaves_local_checkpoint_and_no_fallback_copy(self, guard):
        with self.assertRaises(StorageOffline):
            publish_checkpoints(self.local, self.remote, IDENTITY)
        self.assertEqual(list(self.remote.iterdir()), [])
        self.assertTrue(self.checkpoint.exists())

    @patch('knowledgecenter.backup_copy.require_nas_mount')
    @patch('knowledgecenter.backup_copy.digest', side_effect=['original', 'corrupt'])
    def test_corrupt_copy_is_not_published(self, digest, guard):
        with self.assertRaisesRegex(OSError, 'backup_copy_checksum_mismatch'):
            publish_checkpoints(self.local, self.remote, IDENTITY)
        self.assertEqual(list(self.remote.iterdir()), [])
        self.assertTrue(self.checkpoint.exists())

    @patch('knowledgecenter.backup_copy.require_nas_mount')
    def test_partial_files_are_not_copied(self, guard):
        (self.local / 'unfinished.partial').write_bytes(b'not-complete')
        publish_checkpoints(self.local, self.remote, IDENTITY)
        self.assertFalse((self.remote / 'unfinished.partial').exists())


if __name__ == '__main__':
    unittest.main()
