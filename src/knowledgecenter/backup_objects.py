"""Bounded-memory publication of completed KCB1 checkpoints to OSS/S3.

ETags identify multipart parts only. A complete GET and SHA-256 comparison is
required before reporting success; existing keys are never intentionally replaced.
"""

import hashlib
import math
import os
import secrets
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from .backup_copy import CHECKPOINT_NAME
from .common import Problem

MAX_BACKUP = 512 * 1024**3


def probe_multipart(store):
    """Only synthetic bytes under the connection's random probes namespace."""
    name = "full-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4) + ".kcb"
    with tempfile.TemporaryDirectory(prefix="backup-probe-") as directory:
        path = Path(directory) / name
        path.write_bytes(b"KCB1" + secrets.token_bytes(128))
        try:
            publish_file(store, path)
        finally:
            store.delete(name)
        # Exercise AbortMultipartUpload permission with a new, unpublished upload.
        abort_key = store.prefix + name + "-abort"
        initial = xml(
            store.request("POST", abort_key, query={"uploads": ""}, limit=65536),
            "InitiateMultipartUploadResult",
        )
        upload_id = initial.findtext("UploadId")
        if not upload_id or len(upload_id) > 2048:
            raise Problem("backup_response_invalid", "备份分片标识无效", 503)
        store.request("DELETE", abort_key, query={"uploadId": upload_id}, limit=65536)


def xml(raw, name):
    try:
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise ValueError
        root = ET.fromstring(raw)
        for node in root.iter():
            node.tag = node.tag.split("}")[-1]
        if root.tag != name:
            raise ValueError
        return root
    except ET.ParseError, ValueError:
        raise Problem("backup_response_invalid", "备份存储响应无效，结果尚未确认", 503) from None


def remote_digest(store, name, *, limit=MAX_BACKUP, missing=False):
    checksum, size = hashlib.sha256(), 0

    def consume(chunk):
        nonlocal size
        checksum.update(chunk)
        size += len(chunk)

    result = store.request("GET", store.prefix + name, missing=missing, limit=limit, sink=consume)
    return None if result is None else {"sha256": checksum.hexdigest(), "bytes": size}


def publish_file(store, path: Path):
    if not CHECKPOINT_NAME.fullmatch(path.name):
        raise Problem("backup_invalid_file", "只允许发布已完成的加密检查点", 422)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 4 < before.st_size <= MAX_BACKUP:
            raise Problem("backup_invalid_file", "加密检查点无效或超过 512 GiB", 422)
        if stream.read(4) != b"KCB1":
            raise Problem("backup_invalid_file", "不允许上传未加密的备份", 422)
        stream.seek(0)
        expected = {"sha256": hashlib.file_digest(stream, "sha256").hexdigest(), "bytes": before.st_size}
        existing = remote_digest(store, path.name, limit=before.st_size, missing=True)
        if existing is not None:
            if existing != expected:
                raise Problem("backup_conflict", "目标已有不同内容，未覆盖检查点", 409)
            return {**expected, "copied": False}
        stream.seek(0)
        key = store.prefix + path.name
        forbid = {"x-oss-forbid-overwrite": "true"} if store.config["provider"] == "oss" else {}
        initial = xml(
            store.request("POST", key, query={"uploads": ""}, headers=forbid, limit=65536),
            "InitiateMultipartUploadResult",
        )
        upload_id = initial.findtext("UploadId")
        if not upload_id or len(upload_id) > 2048:
            raise Problem("backup_response_invalid", "备份分片标识无效", 503)
        complete = ET.Element("CompleteMultipartUpload")
        # 8–53 MiB per part for files up to 512 GiB; never exceed 10,000 parts.
        part_size = max(8 * 1024**2, math.ceil(before.st_size / 10000 / 1024**2) * 1024**2)
        try:
            number = 0
            while chunk := stream.read(part_size):
                number += 1
                if number > 10000:
                    raise Problem("backup_source_changed", "备份文件在发布期间发生变化", 409)
                headers = {}
                store.request(
                    "PUT",
                    key,
                    query={"uploadId": upload_id, "partNumber": number},
                    raw=chunk,
                    response_headers=headers,
                    limit=65536,
                )
                etag = headers.get("etag")
                if not etag or len(etag) > 256:
                    raise Problem("backup_response_invalid", "备份分片校验标识缺失", 503)
                part = ET.SubElement(complete, "Part")
                ET.SubElement(part, "PartNumber").text = str(number)
                ET.SubElement(part, "ETag").text = etag
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise Problem("backup_source_changed", "备份文件在发布期间发生变化", 409)
            headers = forbid if store.config["provider"] == "oss" else {"if-none-match": "*"}
            headers = {**headers, "content-type": "application/xml"}
            raw = store.request(
                "POST",
                key,
                query={"uploadId": upload_id},
                raw=ET.tostring(complete),
                headers=headers,
                limit=65536,
            )
            # CompleteMultipartUpload can return HTTP 200 with an embedded Error.
            xml(raw, "CompleteMultipartUploadResult")
            if remote_digest(store, path.name, limit=before.st_size) != expected:
                raise Problem("backup_integrity", "备份读回摘要不一致，未确认发布成功", 503)
        except Exception:
            # Abort only this upload's uncommitted parts, never an object or a prefix.
            try:
                store.request("DELETE", key, query={"uploadId": upload_id}, missing=True, limit=65536)
            except Exception:
                pass
            # An uncertain complete is NOT automatically replayed. A later explicit
            # sync compares the existing object with the same local checkpoint.
            raise
        return {**expected, "copied": True}


def publish_checkpoints(store, directory):
    copied = verified = total = 0
    files = sorted(Path(directory).glob("*.kcb"))
    if not files:
        raise Problem("backup_missing", "本机没有可同步的加密检查点，请先创建完整备份", 409)
    for path in files:
        result = publish_file(store, path)
        copied += int(result["copied"])
        verified += int(not result["copied"])
        total += result["bytes"]
    return {"status": "success", "copied": copied, "verified": verified, "bytes": total}
