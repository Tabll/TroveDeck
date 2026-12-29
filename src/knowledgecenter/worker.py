"""Single controlled importer: no SQL credentials, vault keys or user tokens."""

import hashlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
from qdrant_client import models as qm

from . import embedding
from .common import Problem
from .config import settings
from .knowledge import check_source, qdrant, safe_relative, source_file

log = logging.getLogger("worker")
API = os.environ.get("KB_SERVICE_URL", "http://kb-service:8000")


def call(path, data=None):
    token = settings().worker_token_file.read_text().strip()
    with httpx.Client(
        timeout={"jobs/embed": 240, "worker-error": 2}.get(path, 120),
        trust_env=False,
        follow_redirects=False,
        headers={"Authorization": "Bearer " + token},
    ) as client:
        result = (
            client.get(API + "/internal/v1/" + path)
            if data is None
            else client.post(API + "/internal/v1/" + path, json=data)
        )
        if result.is_error:
            try:
                code = result.json()["error"]["code"]
                if (
                    isinstance(code, str)
                    and code.replace("_", "").isalpha()
                    and code.islower()
                    and len(code) <= 80
                ):
                    raise Problem(code, "内部操作失败", result.status_code)
            except ValueError, KeyError, TypeError:
                pass
        result.raise_for_status()
        return result.json()


def report_failure(error, phase):
    # The worker stays on the internal network. Never forward a job, path, exception text or lease.
    if os.environ.get("KB_SENTRY_RELAY") != "enabled" or isinstance(error, Problem):
        return
    try:
        if settings().environment in {"test", "restore"}:
            return
        # Use only fixed classes. Never extract an HTTP message, internal URL or request object.
        kinds = (
            TimeoutError, OSError, ValueError, TypeError, KeyError,
            httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout,
            httpx.ConnectError, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError,
            httpx.HTTPStatusError, httpx.HTTPError, Exception,
        )
        kind = next(cls.__name__ for cls in kinds if isinstance(error, cls))
        tb, line = error.__traceback__, None
        while tb:
            if tb.tb_frame.f_globals.get("__name__") == __name__:
                line = tb.tb_lineno
            tb = tb.tb_next
        if line:
            call("worker-error", {"kind": kind, "line": line, "phase": phase})
    except Exception:
        pass  # Reporting failure must not affect leases, publication or the main loop.


def pressure():
    if shutil.disk_usage(settings().data_root).free < settings().import_min_disk_free_gib * 1024**3:
        return True
    memory = Path("/proc/meminfo")
    if memory.exists():
        available = next(
            int(x.split()[1]) for x in memory.read_text().splitlines() if x.startswith("MemAvailable:")
        )
        if available < settings().import_min_host_memory_gib * 1024 * 1024:
            return True
    for resource in ["memory", "io"]:
        path = Path("/proc/pressure") / resource
        if path.exists():
            value = float(path.read_text().splitlines()[0].split("avg10=")[1].split()[0])
            if value > 10:
                return True
    return False


def scan():
    for library in call("libraries")["items"]:
        if library.get("proxied"):
            call("libraries/" + library["id"] + "/scan", {})
            continue
        root = settings().source_root / library["directory"]
        marker = root / ".kb-source-id"
        data = {
            "scan_id": str(uuid4()),
            "library_id": library["id"],
            "source_id": library["source_id"],
            "scan_generation": library["scan_generation"],
            "storage_version": library.get("storage_version", 0),
            "healthy": False,
            "files": [],
        }
        try:
            check_source()
            if (
                not root.is_dir()
                or not marker.is_file()
                or marker.read_text().strip() != library["source_id"]
            ):
                call("scan", data)
                continue
            for parent, dirs, files in os.walk(
                root, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)
            ):
                dirs[:] = [d for d in dirs if not d.startswith(".") and not (Path(parent) / d).is_symlink()]
                for filename in files:
                    path = Path(parent) / filename
                    if path.is_symlink() or filename.startswith("."):
                        continue
                    try:
                        relative = safe_relative(path.relative_to(root).as_posix())
                    except Problem:
                        continue
                    before = path.stat()
                    if before.st_size > settings().upload_max_bytes or time.time() - before.st_mtime < 3:
                        # Do not count existing records as missing during a half-written upload.
                        raise OSError("source_unstable")
                    checksum = hashlib.sha256()
                    with path.open("rb") as stream:
                        for block in iter(lambda: stream.read(1024 * 1024), b""):
                            checksum.update(block)
                    after = path.stat()
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise OSError("source_unstable")
                    data["files"].append(
                        {"path": relative, "size": before.st_size, "sha256": checksum.hexdigest()}
                    )
            if marker.read_text().strip() != library["source_id"]:
                raise OSError("source_changed")
            check_source()
            data["healthy"] = True
        except OSError, Problem:
            data["files"] = []
        call("scan", data)


def ensure_collection(client, target=None):
    embedding.ensure_collection(client, target or embedding.local_descriptor())


def embedding_item(chunk, target):
    # Only immutable headings from this revision belong in the vector. Never alter citation text.
    if "image" in chunk:
        return {"text": chunk["text"], "image": chunk["image"]}
    text, location = chunk["text"], chunk["location"]
    if embedding.chunk_version(target) == embedding.CHUNK_VERSION and location.get("kind") != "heading":
        context = " › ".join(location.get("heading_path", []))[-240:]
        if context:
            text = context + "\n" + text
    return {"text": text}


def process(job, client):
    lease = {"job_id": job["id"], "lease_token": job["lease_token"]}
    stopped, expired = threading.Event(), threading.Event()

    def heartbeat():
        while not stopped.wait(30):
            try:
                call("jobs/renew", lease)
            except Exception as error:
                expired.set()
                report_failure(error, "renew")
                return

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        target = job.get("embedding") or embedding.local_descriptor()
        index_enabled = target.get("index_enabled", True)
        if index_enabled:
            ensure_collection(client, target)
        with tempfile.TemporaryDirectory(prefix="kc-parse-") as directory:
            copy = Path(directory) / Path(job["source_path"]).name
            if job.get("proxied"):
                token = settings().worker_token_file.read_text().strip()
                with httpx.Client(timeout=120, trust_env=False, follow_redirects=False) as transport:
                    with transport.stream(
                        "POST",
                        API + "/internal/v1/jobs/original",
                        json=lease,
                        headers={"Authorization": "Bearer " + token},
                    ) as response:
                        response.raise_for_status()
                        size = 0
                        with copy.open("wb") as output:
                            for block in response.iter_bytes(1024 * 1024):
                                size += len(block)
                                if size > settings().upload_max_bytes:
                                    raise Problem("file_too_large", "原件超过大小上限", 413)
                                output.write(block)
            else:
                original = source_file(SimpleNamespace(directory=job["directory"]), job["source_path"])
                shutil.copyfile(original, copy)
            if hashlib.sha256(copy.read_bytes()).hexdigest() != job["content_hash"]:
                raise Problem("source_changed", "原件变化")
            child = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "knowledgecenter.parse_task",
                    str(copy),
                    "--structure",
                    embedding.chunk_version(target),
                    *(["--images"] if target["supports_images"] else []),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                output, _ = child.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.communicate()
                raise Problem("parser_timeout", "解析超时，请拆分文档后重试") from None
            if child.returncode:
                raise Problem("parser_resource_limit", "解析超过资源限额")
            parsed = json.loads(output)
            if parsed.get("error"):
                raise Problem(parsed["error"], "文档无法解析")
            chunks = parsed["chunks"]
        revision = embedding.revision_for(job["content_hash"], target)
        for position, chunk in enumerate(chunks):
            chunk["id"] = embedding.chunk_id(job["document_id"], revision, position)
        batch_size = 1 if target["supports_images"] else 4
        for offset in range(0, len(chunks) if index_enabled else 0, batch_size):
            if expired.is_set():
                raise Problem("stale_job", "租约已失效")
            group = chunks[offset : offset + batch_size]
            vectors = call(
                "jobs/embed",
                {**lease, "request_id": str(uuid4()), "items": [embedding_item(c, target) for c in group]},
            )
            points = [
                qm.PointStruct(
                    id=chunk["id"],
                    vector={
                        "dense": vector["dense"],
                        **({"sparse": qm.SparseVector(**vector["sparse"])} if target["sparse"] else {}),
                    },
                    payload={
                        "library_id": job["library_id"],
                        "document_id": job["document_id"],
                        "revision": revision,
                    },
                )
                for chunk, vector in zip(group, vectors["vectors"], strict=True)
            ]
            # Recheck after the potentially slow model call, before each index write.
            call("jobs/renew", lease)
            client.upsert(target["collection"], points, wait=True)
        found = client.count(
            target["collection"],
            count_filter=qm.Filter(
                must=[
                    qm.FieldCondition(key="document_id", match=qm.MatchValue(value=job["document_id"])),
                    qm.FieldCondition(key="revision", match=qm.MatchValue(value=revision)),
                ]
            ),
            exact=True,
        ).count if index_enabled else len(chunks)
        if found != len(chunks):
            raise Problem("index_incomplete", "索引写入不完整")
        call(
            "jobs/publish",
            {
                **lease,
                "content_hash": job["content_hash"],
                "revision": revision,
                "model_revision": target["revision"],
                "chunks": [{"id": c["id"], "text": c["text"], "location": c["location"]} for c in chunks],
            },
        )
        log.info("import_complete document=%s chunks=%d", job["document_id"], len(chunks))
    except Exception as error:
        code = error.code if isinstance(error, Problem) else "parser_or_index_unavailable"
        log.warning(
            "import_failed document=%s code=%s error_type=%s", job["document_id"], code, type(error).__name__
        )
        try:
            call("jobs/fail", {**lease, "code": code})
        except Exception:
            pass
        report_failure(error, "import")
    finally:
        stopped.set()
        thread.join(timeout=2)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    next_scan, client = 0, qdrant()
    while True:
        try:
            if pressure():
                time.sleep(15)
                continue
            if time.monotonic() >= next_scan:
                scan()
                next_scan = time.monotonic() + 60
            call("maintenance", {})
            job = call("jobs/claim", {})["job"]
            if job:
                process(job, client)
            else:
                time.sleep(5)
        except Exception as error:
            log.warning("worker_wait error_type=%s", type(error).__name__)
            report_failure(error, "loop")
            time.sleep(10)


if __name__ == "__main__":
    main()
