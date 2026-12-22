"""Small, bounded OSS V4 / S3 SigV4 transport. No redirects or ambient credentials.

Only private object data operations are supported. XML errors and signed headers
never reach application logs. All callers verify SHA-256 after writing/reading.
"""

import asyncio
import hashlib
import hmac
from datetime import UTC, datetime
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET

import httpx

from .assistant_network import resolve_endpoint
from .common import Problem

MAX_OBJECT = 50 * 1024 * 1024


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_query(parameters, provider):
    pairs = sorted((quote(k, safe="~"), quote(str(v), safe="~")) for k, v in parameters.items())
    return "&".join(k + ("=" + v if v or provider != "oss" else "") for k, v in pairs)


def sign(
    method, path, query, headers, credentials, provider, region, bucket, timestamp=None, additional=("host",)
):
    """Sign precisely the encoded path/query sent over HTTP (no path normalization)."""
    timestamp = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    oss = provider == "oss"
    family = "oss" if oss else "amz"
    algorithm = "OSS4-HMAC-SHA256" if oss else "AWS4-HMAC-SHA256"
    headers = {k.lower(): v.strip() for k, v in headers.items()}
    headers["x-" + family + "-date"] = timestamp
    headers["x-" + family + "-content-sha256"] = headers.get(
        "x-" + family + "-content-sha256", "UNSIGNED-PAYLOAD"
    )
    if credentials.get("session_token"):
        headers["x-" + family + "-security-token"] = credentials["session_token"]
    if oss:
        names = sorted(
            k for k in headers if k.startswith("x-oss-") or k in {"content-type", "content-md5", *additional}
        )
        signed = ";".join(sorted(additional))
        canonical_path = "/" + quote(bucket, safe="") + path
    else:
        names = sorted(headers)
        signed = ";".join(names)
        canonical_path = path
    canonical = "\n".join(
        [
            method,
            canonical_path,
            query,
            "".join(f"{key}:{headers[key]}\n" for key in names),
            signed,
            headers["x-" + family + "-content-sha256"],
        ]
    )
    service, terminal, initial = (
        ("oss", "aliyun_v4_request", "aliyun_v4") if oss else ("s3", "aws4_request", "AWS4")
    )
    scope = "/".join([timestamp[:8], region, service, terminal])
    string = "\n".join([algorithm, timestamp, scope, sha(canonical.encode())])
    key = (initial + credentials["secret_key"]).encode()
    for part in [timestamp[:8], region, service, terminal]:
        key = hmac.digest(key, part.encode(), "sha256")
    signature = hmac.new(key, string.encode(), "sha256").hexdigest()
    label = "AdditionalHeaders" if oss else "SignedHeaders"
    headers["authorization"] = (
        f"{algorithm} Credential={credentials['access_key']}/{scope},{label}={signed},Signature={signature}"
    )
    return headers


class PinnedTransport(httpx.BaseTransport):
    def __init__(self, origin, address):
        self.origin = httpx.URL(origin)
        self.address = address
        self.inner = httpx.HTTPTransport(
            trust_env=False, retries=0, limits=httpx.Limits(max_keepalive_connections=0)
        )

    def handle_request(self, request):
        original = request.url
        if (original.scheme, original.host, original.port) != (
            self.origin.scheme,
            self.origin.host,
            self.origin.port,
        ):
            raise Problem("storage_endpoint_changed", "存储连接地址变化，已停止请求", 502)
        request.url = original.copy_with(host=self.address)
        request.extensions["sni_hostname"] = original.host
        try:
            return self.inner.handle_request(request)
        finally:
            request.url = original

    def close(self):
        self.inner.close()


def transport_for(endpoint, allow_private):
    # Called exclusively from sync endpoints / background threads, never the event loop.
    address = asyncio.run(resolve_endpoint(endpoint, allow_private))
    return PinnedTransport(endpoint, address)


class ObjectStore:
    def __init__(self, config, credentials, *, prefix=""):
        self.config, self.credentials = config, credentials
        url = httpx.URL(config["endpoint"])
        self.bucket = config["bucket"]
        self.path_style = config["provider"] == "s3" and config.get("path_style", True)
        if not self.path_style:
            url = url.copy_with(host=self.bucket + "." + url.host)
        self.endpoint = str(url).rstrip("/")
        self.prefix = "/".join(p.strip("/") for p in [config["prefix"], prefix] if p.strip("/")) + "/"

    def request(
        self, method, key="", *, query=None, raw=b"", headers=None, missing=False,
        limit=MAX_OBJECT, sink=None, response_headers=None,
    ):
        path = "/" + (quote(self.bucket, safe="") + "/" if self.path_style else "") + quote(key, safe="/~")
        params = canonical_query(query or {}, self.config["provider"])
        base = {"host": httpx.URL(self.endpoint).netloc.decode()}
        if method in {"PUT", "POST"}:
            base.update({"content-type": "application/octet-stream", "content-length": str(len(raw))})
        if self.config["provider"] == "s3":
            base["x-amz-content-sha256"] = sha(raw)
        base.update(headers or {})
        signed = sign(
            method,
            path,
            params,
            base,
            self.credentials,
            self.config["provider"],
            self.config["region"],
            self.bucket,
        )
        try:
            with httpx.Client(
                transport=transport_for(self.endpoint, self.config.get("allow_private", False)),
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(60, connect=10, write=60, pool=10),
            ) as client:
                with client.stream(
                    method,
                    self.endpoint + path + ("?" + params if params else ""),
                    content=raw,
                    headers=signed,
                ) as response:
                    if response.status_code == 404 and missing:
                        return None
                    if response.status_code in {409, 412}:
                        raise Problem("storage_conflict", "目标对象已存在或发生变化，未覆盖现有内容", 409)
                    if response.status_code not in {200, 201, 204}:
                        raise Problem(
                            "storage_request_failed",
                            f"对象存储请求失败（HTTP {response.status_code}），请检查权限、区域与连接",
                            503,
                        )
                    if response_headers is not None:
                        response_headers.update(response.headers)
                    data, received = bytearray(), 0
                    for chunk in response.iter_bytes(1024 * 1024):
                        received += len(chunk)
                        if received > limit:
                            raise Problem("storage_object_too_large", "存储响应超过大小上限", 413)
                        if sink:
                            sink(chunk)
                        else:
                            data.extend(chunk)
                    return bytes(data)
        except httpx.HTTPError:
            raise Problem(
                "storage_unavailable", "对象存储连接中断，结果尚未确认；请恢复连接后核对", 503
            ) from None

    def read(self, key, *, missing=False, limit=MAX_OBJECT):
        from .storage import key_safe

        key_safe(key)
        return self.request("GET", self.prefix + key, missing=missing, limit=limit)

    def put(self, key, raw, *, immutable=False):
        from .storage import key_safe

        key_safe(key)
        headers = {}
        if immutable:
            existing = self.read(key, missing=True)
            if existing is not None:
                if sha(existing) != sha(raw):
                    raise Problem("storage_integrity", "目标已有不同内容，未覆盖文件", 409)
                return
            headers = (
                {"x-oss-forbid-overwrite": "true"}
                if self.config["provider"] == "oss"
                else {"if-none-match": "*"}
            )
        self.request("PUT", self.prefix + key, raw=raw, headers=headers)
        if sha(self.read(key)) != sha(raw):
            raise Problem("storage_integrity", "写入后的摘要核对失败，结果尚未确认", 503)

    def delete(self, key):
        from .storage import key_safe

        key_safe(key)
        self.request("DELETE", self.prefix + key)
        if self.read(key, missing=True) is not None:
            raise Problem("storage_delete_pending", "对象删除尚未确认，请稍后核对", 503)

    def list(self, prefix=""):
        token, seen, result = None, set(), {}
        wanted = self.prefix + prefix
        while True:
            query = {"list-type": "2", "prefix": wanted, "max-keys": "1000", "encoding-type": "url"}
            if token:
                query["continuation-token"] = token
            raw = self.request("GET", query=query, limit=4 * 1024 * 1024)
            try:
                if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                    raise ValueError
                root = ET.fromstring(raw)
                for node in root.iter():
                    node.tag = node.tag.split("}")[-1]
                if root.tag != "ListBucketResult":
                    raise ValueError
                encoded = root.findtext("EncodingType") == "url"
                for item in root.findall("Contents"):
                    key = item.findtext("Key")
                    key = unquote(key) if encoded else key
                    size = int(item.findtext("Size"))
                    if not key.startswith(wanted) or size < 0:
                        raise ValueError
                    if key.endswith("/"):
                        continue
                    relative = key[len(self.prefix) :]
                    from .storage import key_safe

                    key_safe(relative)
                    if relative in result:
                        raise ValueError
                    result[relative] = size
                if len(result) > 200000:
                    raise ValueError
                if root.findtext("IsTruncated") == "false":
                    return result
                if root.findtext("IsTruncated") != "true":
                    raise ValueError
                if not root.findall("Contents") or len(seen) >= 20000:
                    raise ValueError
                token = root.findtext("NextContinuationToken")
                # OSS encodes the continuation token when encoding-type=url; S3 leaves it opaque.
                if token and encoded and self.config["provider"] == "oss":
                    token = unquote(token)
                if not token or token in seen:
                    raise ValueError
                seen.add(token)
            except ET.ParseError, ValueError, TypeError:
                raise Problem(
                    "storage_inventory_invalid", "存储清单不完整或格式无效，未将缺失项当作删除", 503
                ) from None
