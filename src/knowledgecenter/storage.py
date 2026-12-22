"""One current original store. A database fence covers reads, writes and cutover.

The existing NAS mount remains the default; an object store is activated only by
an explicitly confirmed, verified migration. Worker never receives credentials.
"""

import os
import re
import stat
import tempfile
from pathlib import Path, PurePosixPath

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from .common import Problem
from .config import settings
from .models import StorageBinding
from .object_store import MAX_OBJECT, sha
from .storage_guard import require_nas_mount

LOCK = 62002214
MARKER = ".kb-store-id"


def fence(db, *, write=False, exclusive=False):
    function = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
    db.execute(text(f"SELECT {function}(:key)"), {"key": LOCK})
    # Initialization is committed with the caller, and is safe after test/restore truncation.
    if not db.get(StorageBinding, "originals"):
        db.execute(
            insert(StorageBinding).values(scope="originals", namespace="", version=1).on_conflict_do_nothing()
        )
    binding = db.scalar(
        select(StorageBinding)
        .where(StorageBinding.scope == "originals")
        .execution_options(populate_existing=True)
    )
    if write and binding.migration_id:
        raise Problem(
            "storage_migrating", "原件正在迁移，写入暂时暂停；可继续阅读，管理员可继续或取消迁移", 409
        )
    if write:
        from .embedding import fence as embedding_fence
        embedding_fence(db, write=True)
    return binding


def key_safe(key):
    path = PurePosixPath(key)
    if (
        not key
        or path.is_absolute()
        or "\\" in key
        or str(path) != key
        or any(p in {".", ".."} for p in path.parts)
        or any(ord(c) < 32 for c in key)
        or len(key.encode()) > 1024
    ):
        raise Problem("invalid_path", "存储路径无效")
    return key


class FileStore:
    def __init__(self, namespace=""):
        self.base = settings().source_root
        if namespace and not re.fullmatch(r"generations/[a-f0-9-]{36}", namespace):
            raise Problem("invalid_path", "存储代次无效")
        self.namespace = namespace
        self.root = self.base / ".storage" / namespace if namespace else self.base

    def check(self):
        if settings().storage_mode == "nas":
            try:
                require_nas_mount(self.base, settings().source_storage_id)
            except OSError:
                raise Problem("source_offline", "NAS 原件目录暂不可用，请稍后重试", 503) from None
        if self.root.is_symlink() or not self.root.resolve().is_relative_to(self.base.resolve()):
            raise Problem("invalid_path", "存储目录越界")

    def path(self, key):
        self.check()
        path = self.root / key_safe(key)
        if not path.resolve().is_relative_to(self.root.resolve()) or any(
            p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(self.base)
        ):
            raise Problem("invalid_path", "文件路径越过存储边界")
        return path

    def read(self, key, *, missing=False, limit=MAX_OBJECT):
        path = self.path(key)
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                raise Problem("invalid_path", "存储路径不是普通文件")
            with path.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise Problem("storage_object_too_large", "原件超过大小上限", 413)
            self.check()
            return raw
        except FileNotFoundError:
            if missing:
                return None
            raise Problem("source_offline", "原件暂不可用", 503) from None
        except OSError:
            raise Problem("source_offline", "原件存储暂不可用", 503) from None

    def put(self, key, raw, *, immutable=False):
        path = self.path(key)
        try:
            if immutable:
                current = self.read(key, missing=True)
                if current is not None:
                    if sha(current) != sha(raw):
                        raise Problem("archive_integrity", "已有原件摘要不同，未覆盖文件", 409)
                    return
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
            descriptor, temporary = tempfile.mkstemp(prefix=".storage-", dir=path.parent)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                if immutable:
                    try:
                        os.link(temporary, path)
                    except FileExistsError:
                        if sha(self.read(key)) != sha(raw):
                            raise Problem("archive_integrity", "已有原件摘要不同，未覆盖文件", 409) from None
                else:
                    os.replace(temporary, path)
                if sha(self.read(key)) != sha(raw):
                    raise Problem("storage_integrity", "原件保存后核对失败", 503)
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
            self.check()
        except OSError:
            raise Problem("source_offline", "保存结果尚未确认，请恢复连接后核对", 503) from None

    def delete(self, key):
        try:
            self.path(key).unlink(missing_ok=True)
            self.check()
        except OSError:
            raise Problem("source_offline", "删除结果尚未确认，请恢复连接后核对", 503) from None

    def list(self, prefix=""):
        self.check()
        root = self.path(prefix.rstrip("/")) if prefix else self.root
        result = {}
        try:
            if not root.is_dir():
                raise OSError("source_missing")
            for parent, dirs, files in os.walk(
                root, followlinks=False, onerror=lambda error: (_ for _ in ()).throw(error)
            ):
                dirs[:] = [d for d in dirs if d != ".storage"]
                if any((Path(parent) / d).is_symlink() for d in dirs):
                    raise Problem("invalid_path", "迁移范围内有符号链接，请先核对")
                for filename in files:
                    path = Path(parent) / filename
                    key = path.relative_to(self.root).as_posix()
                    self.path(key)
                    info = path.stat()
                    if not stat.S_ISREG(info.st_mode):
                        raise Problem("invalid_path", "迁移范围内存在特殊文件")
                    result[key] = info.st_size
            self.check()
            return result
        except OSError:
            raise Problem("source_offline", "原件清单读取失败，未将缺失项当作删除", 503) from None


def descriptor(binding):
    return {"connection_id": binding.connection_id, "namespace": binding.namespace}


def from_descriptor(value):
    if not value.get("connection_id"):
        return FileStore(value.get("namespace", ""))
    from .storage_config import connection_store

    return connection_store(value["connection_id"], value.get("namespace", ""))


def current(db, *, write=False):
    binding = fence(db, write=write)
    store = from_descriptor(descriptor(binding))
    check_identity(store, binding.namespace)
    return store


def check_identity(store, namespace):
    if isinstance(store, FileStore):
        store.check()
    if namespace and store.read(MARKER, limit=256) != namespace.encode():
        raise Problem("storage_identity_mismatch", "原件存储身份不匹配，已停止访问", 503)


def library_key(library, path):
    # directory is a server-generated UUID, never a user-chosen absolute path.
    if not re.fullmatch(r"[a-f0-9-]{36}", library.directory):
        raise Problem("invalid_path", "资料库目录无效")
    return key_safe(library.directory + "/" + path)


def check_library(store, library):
    if store.read(library_key(library, ".kb-source-id"), limit=256) != library.source_id.encode():
        raise Problem("source_offline", "资料库原件身份不匹配", 503)


def read_original(db, library, path, *, checksum=None, revision=False, missing=False, limit=MAX_OBJECT):
    store = current(db)
    check_library(store, library)
    key = library_key(library, ".versions/" + checksum + "/original" if revision else path)
    raw = store.read(key, missing=missing, limit=limit)
    if raw is not None and checksum and sha(raw) != checksum:
        raise Problem("source_changed", "原件摘要不匹配，请刷新后核对", 409)
    return raw


def archive(db, library, raw, checksum):
    if not re.fullmatch("[a-f0-9]{64}", checksum) or sha(raw) != checksum:
        raise Problem("archive_integrity", "历史原件摘要不匹配", 503)
    store = current(db, write=True)
    check_library(store, library)
    store.put(library_key(library, ".versions/" + checksum + "/original"), raw, immutable=True)
