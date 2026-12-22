"""Fetch public raster images without cookies, proxies, private-network access or DNS rebinding."""

import ipaddress
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import APIRouter, Request
from pydantic import Field

from .actions import Input
from .article_content import IMAGE_MAX_BYTES, image_data, validate_image_url
from .common import Problem, audit
from .db import transaction
from .knowledge import library_get

router = APIRouter(prefix="/api/v1")
_downloads = threading.BoundedSemaphore(2)
_dns = ThreadPoolExecutor(max_workers=2, thread_name_prefix="article-image-dns")


def public_target(value: str) -> tuple[httpx.URL, str]:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 80, 443}
            or any(ord(c) < 33 for c in value)
            or len(value) > 4096
        ):
            raise ValueError
        url = httpx.URL(value)
    except (ValueError, httpx.InvalidURL):
        raise Problem("unsafe_image_url", "图片地址必须是公开的 HTTP(S) 地址") from None
    host = url.host
    if host.lower().rstrip(".").endswith((".localhost", ".local", ".internal")) or host == "localhost":
        raise Problem("unsafe_image_url", "不读取本机或内网图片，请上传图片文件")
    future = _dns.submit(
        socket.getaddrinfo, host, url.port or (443 if url.scheme == "https" else 80), 0, socket.SOCK_STREAM
    )
    try:
        addresses = [ipaddress.ip_address(item[4][0]) for item in future.result(timeout=3)]
    except (OSError, ValueError, TimeoutError):
        future.cancel()
        raise Problem("image_unavailable", "图片地址无法解析，请稍后重试或上传图片") from None
    if not addresses or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
        for ip in addresses
    ):
        raise Problem("unsafe_image_url", "不读取本机或内网图片，请上传图片文件")
    # Connect to the already validated numeric address. Preserve Host and TLS SNI separately.
    return url, str(addresses[0])


def download_image(value: str) -> str:
    deadline = time.monotonic() + 25
    # Different hostnames may resolve to the same IP. A fresh connection on every hop
    # ensures a redirected hostname gets its own TLS hostname verification.
    with httpx.Client(
        timeout=httpx.Timeout(6, connect=5),
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_connections=2, max_keepalive_connections=0),
    ) as client:
        for _ in range(4):
            if time.monotonic() > deadline:
                raise Problem("image_unavailable", "图片读取超时，请重试或上传图片")
            client.cookies.clear()
            url, address = public_target(value)
            pinned = url.copy_with(host=address)
            try:
                with client.stream(
                    "GET",
                    pinned,
                    headers={
                        "Host": url.netloc.decode(),
                        "Accept": "image/png,image/jpeg,image/webp,image/gif",
                        "Accept-Encoding": "identity",
                    },
                    extensions={"sni_hostname": url.host},
                ) as response:
                    if time.monotonic() > deadline:
                        raise Problem("image_unavailable", "图片读取超时，请重试或上传图片")
                    if response.status_code in {301, 302, 303, 307, 308}:
                        value = urljoin(str(url), response.headers.get("location", ""))
                        if not response.headers.get("location"):
                            break
                        continue
                    if response.status_code != 200:
                        raise Problem("image_unavailable", "原站未允许读取图片，请重试或上传图片")
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise Problem("invalid_image", "图片响应格式不受支持，请上传图片文件")
                    content = bytearray()
                    for block in response.iter_raw():
                        content.extend(block)
                        if len(content) > IMAGE_MAX_BYTES:
                            raise Problem("image_too_large", "每张图片最大 5 MiB")
                        if time.monotonic() > deadline:
                            raise Problem("image_unavailable", "图片读取超时，请重试或上传图片")
                    return image_data(bytes(content))
            except httpx.HTTPError:
                raise Problem("image_unavailable", "图片暂时无法读取，请重试或上传图片") from None
    raise Problem("image_unavailable", "图片重定向过多，请上传图片文件")


class ImageImport(Input):
    source: str = Field(min_length=1, max_length=7 * 1024 * 1024)


@router.post("/libraries/{library_id}/article-images")
def import_image(library_id: str, data: ImageImport, request: Request):
    from .app import actor_for

    with transaction() as db:
        actor = actor_for(db, request, write=True)
        actor.human()
        library_get(db, actor, library_id, "kb:write")
    if not _downloads.acquire(blocking=False):
        raise Problem("image_busy", "图片处理中，请稍后重试", 429)
    try:
        result = (
            validate_image_url(data.source)
            if data.source.startswith("data:")
            else download_image(data.source)
        )
        with transaction() as db:
            actor = actor_for(db, request, write=True)
            library_get(db, actor, library_id, "kb:write")
            audit(db, actor, "kb.article_image", library_id, encoded_bytes=len(result))
        return {"data_url": result}
    finally:
        _downloads.release()
