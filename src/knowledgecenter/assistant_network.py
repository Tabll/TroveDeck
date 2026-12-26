"""Pinned, bounded outgoing connections; configured by administrators, never by a model."""

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from .common import Problem


def validate_endpoint(value, allow_private=False):
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or any(ord(c) < 33 for c in value)
            or len(value) > 2000
            or (parsed.scheme != "https" and not allow_private)
        ):
            raise ValueError
        _ = parsed.port
    except ValueError:
        raise Problem(
            "invalid_endpoint", "请输入无账号、查询参数和片段的 HTTPS 地址；内网 HTTP 需明确开启", 422
        ) from None
    return value.rstrip("/")


async def resolve_endpoint(value, allow_private, *, preferred=None):
    validate_endpoint(value, allow_private)
    url = httpx.URL(value)
    try:
        records = await asyncio.wait_for(
            asyncio.to_thread(
                socket.getaddrinfo,
                url.host,
                url.port or (443 if url.scheme == "https" else 80),
                0,
                socket.SOCK_STREAM,
            ),
            5,
        )
        addresses = [ipaddress.ip_address(item[4][0]) for item in records]
    except OSError, ValueError, TimeoutError:
        raise Problem("endpoint_unavailable", "服务地址无法解析，请检查配置", 502) from None
    if not addresses or any(
        ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
        or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
        or (not allow_private and not ip.is_global)
        or (url.scheme == "http" and ip.is_global)
        for ip in addresses
    ):
        raise Problem("endpoint_rejected", "服务地址不在允许的网络范围内", 422)
    # DNS rotation may only change the order. Reuse a pin only after checking
    # every answer, and only while the pin is still in this fresh response.
    if preferred is not None and any(str(ip) == preferred for ip in addresses):
        return preferred
    return str(addresses[0])


def _transport(library, *, keepalive=False):
    return library.AsyncHTTPTransport(
        trust_env=False,
        retries=0,
        limits=library.Limits(
            max_connections=4, max_keepalive_connections=1 if keepalive else 0, keepalive_expiry=10
        ),
    )


class ModelSession:
    """One sequential execution, ending even when suspended for approval."""

    def __init__(self):
        self._key = self._address = self._pool = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self._close()

    async def _close(self):
        if self._pool is not None:
            await self._pool.aclose()
            self._key = self._address = self._pool = None

    async def borrow(self, library, connection):
        # Only the transport survives a round. Each request gets a new client,
        # headers and cookie jar. No credentials or responses in the pool key.
        private = connection["config"].get("allow_private", False)
        key = (
            library,
            connection["id"],
            connection["version"],
            connection["protocol"],
            connection["config"]["model"],
            private,
            connection["endpoint"],
        )
        address = await resolve_endpoint(
            connection["endpoint"], private, preferred=self._address if key == self._key else None
        )
        if key != self._key or address != self._address:
            await self._close()
            self._pool = _transport(library, keepalive=True)
            self._key, self._address = key, address
        return address, self._pool


def pinned_transport(library, endpoint, address, *, limit=4 * 1024 * 1024, pool=None):
    origin = library.URL(endpoint)

    class LimitedStream(library.AsyncByteStream):
        def __init__(self, stream):
            self.stream = stream

        async def __aiter__(self):
            size = 0
            async for chunk in self.stream:
                size += len(chunk)
                if size > limit:
                    raise Problem("provider_response_limit", "服务响应超过本次请求上限", 502)
                yield chunk

        async def aclose(self):
            await self.stream.aclose()

    class Pinned(library.AsyncBaseTransport):
        def __init__(self):
            self.inner = pool if pool is not None else _transport(library)

        async def handle_async_request(self, request):
            if (request.url.scheme, request.url.host, request.url.port) != (
                origin.scheme,
                origin.host,
                origin.port,
            ):
                raise Problem("endpoint_changed", "外部服务尝试更换连接地址，已停止", 502)
            original = request.url
            request.url = original.copy_with(host=address)
            request.headers["host"] = original.netloc.decode()
            request.extensions["sni_hostname"] = original.host
            try:
                response = await self.inner.handle_async_request(request)
            finally:
                request.url = original
            if response.is_redirect:
                await response.aclose()
                raise Problem("endpoint_redirect", "服务发生重定向，请管理员配置最终地址", 502)
            response.stream = LimitedStream(response.stream)
            return response

        async def aclose(self):
            if pool is None:
                await self.inner.aclose()

    return Pinned()


async def client_for(connection, *, library=httpx):
    session = connection.get("_model_session")
    if session is not None:
        address, pool = await session.borrow(library, connection)
    else:
        address = await resolve_endpoint(
            connection["endpoint"], connection["config"].get("allow_private", False)
        )
        pool = None
    return library.AsyncClient(
        transport=pinned_transport(library, connection["endpoint"], address, pool=pool),
        trust_env=False,
        follow_redirects=False,
        timeout=library.Timeout(60, connect=10, write=30, pool=10),
        headers={"Accept-Encoding": "identity"},
    )
