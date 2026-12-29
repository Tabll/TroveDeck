"""Opt-in Sentry client. Only explicitly constructed, bounded events cross this boundary."""

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager, suppress
from typing import Literal
from uuid import UUID

from pydantic import Field
from sentry_sdk import Client
from sentry_sdk.transport import HttpTransport

from . import __version__
from .actions import Input
from .common import Problem
from .config import Settings, settings

log = logging.getLogger(__name__)
_client: Client | None = None
_lock = threading.Lock()
_recent = {"web": deque(), "service": deque()}


class _Transport(HttpTransport):
    """Keep the SDK's bounded async transport and rate limits, never log response bodies."""

    TIMEOUT = 5
    accepted = False

    def _get_pool_options(self):
        # The DSN authorizes precisely one destination. Do not follow redirects or replay a POST.
        return {**super()._get_pool_options(), "retries": False}

    def _handle_response(self, response, envelope):
        self._update_rate_limits(response)
        self.accepted = 200 <= response.status < 300
        if not self.accepted:
            log.warning("sentry_delivery_failed status=%d", response.status)


def _make_client(config: Settings) -> Client | None:
    if config.environment in {"test", "restore"} or config.component != "service":
        return None
    dsn = config.sentry_dsn.get_secret_value().strip()
    if not dsn:
        return None
    try:
        if not re.fullmatch(
            r"https://[A-Za-z0-9_-]+@[A-Za-z0-9.-]+(?::[0-9]+)?/(?:[\w-]+/)*[1-9][0-9]*", dsn
        ):
            raise ValueError
        release = config.sentry_release or f"trovedeck@{__version__}"
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9@._+-]{0,99}", release):
            raise ValueError
        # An independent client, never installed on the global scope. No hooks for
        # framework exceptions, logging, SQL, HTTP, MCP, models or subprocesses.
        return Client(
            dsn=dsn,
            environment=config.environment,
            release=release,
            server_name="kb-service",
            transport=_Transport,
            transport_queue_size=32,
            shutdown_timeout=2,
            default_integrations=False,
            auto_enabling_integrations=False,
            auto_session_tracking=False,
            send_client_reports=False,
            enable_backpressure_handling=False,
            debug=False,
            spotlight=False,
            http_proxy="",
            https_proxy="",
            max_breadcrumbs=0,
            attach_stacktrace=False,
            max_request_body_size="never",
            data_collection={
                "user_info": False,
                "stack_frame_variables": False,
                "frame_context_lines": 0,
                "http_bodies": [],
                "url_query_params": {"mode": "off"},
                "cookies": {"mode": "off"},
                "http_headers": {"request": {"mode": "off"}},
                "database_query_data": False,
                "gen_ai": {"inputs": False, "outputs": False},
                "mcp": {"inputs": False, "outputs": False},
            },
        )
    except Exception:
        log.warning("sentry_configuration_invalid")
        return None


@contextmanager
def reporting(config: Settings, *, stage: Callable[[], str] | None = None):
    global _client
    _client = _make_client(config)
    try:
        yield _client
    except Exception as error:
        phase = stage() if stage else ""
        capture(error, "lifecycle", route=phase if phase in {"startup", "serving", "shutdown"} else "")
        raise
    finally:
        client, _client = _client, None
        if client:
            with suppress(Exception):
                client.close()


def enabled() -> bool:
    return _client is not None


def _admit(component: str, key: tuple | None) -> bool:
    # Bound the entire minute's memory, even with many accounts. A noisy browser
    # cannot exhaust the service budget. No event payload is persisted or replayed.
    with _lock:
        now = time.monotonic()
        window = _recent["web" if component == "web" else "service"]
        while window and window[0][0] <= now - 60:
            window.popleft()
        if len(window) >= 60 or (key and any(previous == key for _, previous in window)):
            return False
        window.append((now, key))
        return True


def _send(component, kind, frames, *, operation="", status=None, request_id=None, key=None):
    if not _client or not _admit(component, key):
        return
    tags = {"component": component}
    if status:
        tags["status"] = str(status)
    if request_id:
        tags["request_id"] = request_id
    location = frames[-1] if frames else {}
    source = location.get("filename", "")
    if source:
        source += f":{location['lineno']}"
        if location.get("colno"):
            source += f":{location['colno']}"
    title = " · ".join(filter(None, (component, operation, source)))
    exception = {"type": kind, "value": title}
    if frames:
        exception["stacktrace"] = {"frames": frames}
    event = {
        "level": "error",
        "platform": "javascript" if component == "web" else "python",
        "tags": tags,
        "transaction": operation or component,
        "exception": {"values": [exception]},
        "fingerprint": [component, kind, operation, source],
    }
    if request_id:
        event["event_id"] = UUID(request_id).hex
    return _client.capture_event(event)


def backup_alert(code: str):
    if code in {
        "database_overdue", "full_overdue", "timer_stale", "clock_skew", "queue_stalled",
        "job_stalled", "database_failed", "full_failed", "sync_failed", "retention_failed",
        "monitor_unavailable", "rollback_failed", "special_failed", "special_acceptance_required",
    }:
        _send("service", "BackupAlert", [], operation=code, key=("backup", code))


def capture(error: Exception, component: str, *, route="", request_id=None):
    """Do not stringify exceptions or inspect values, causes, source code or request data."""
    if not _client:
        return
    try:
        status = error.status if isinstance(error, Problem) else (500 if request_id else None)
        if status is not None and status < 500:
            return
        kind = type(error).__name__
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", kind):
            kind = "Exception"
        frames = deque(maxlen=12)
        tb = error.__traceback__
        while tb:
            module = tb.tb_frame.f_globals.get("__name__", "")
            if re.fullmatch(r"knowledgecenter\.[a-z_][a-z0-9_]*", module):
                frames.append(
                    {
                        "filename": module.replace(".", "/") + ".py",
                        "function": tb.tb_frame.f_code.co_name,
                        "lineno": tb.tb_lineno,
                        "in_app": True,
                    }
                )
            tb = tb.tb_next
        return _send(component, kind, list(frames), operation=route, status=status, request_id=request_id)
    except Exception:
        log.warning("sentry_event_dropped")


class WebError(Input):
    source: Literal["vue", "window", "unhandledrejection"]
    kind: Literal[
        "Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "URIError", "AggregateError"
    ]
    script_context: Literal["same_origin", "external", "extension", "unknown"] | None = None
    asset: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,96}\.js$")
    line: int | None = Field(default=None, ge=1, le=1_000_000, strict=True)
    column: int | None = Field(default=None, ge=1, le=10_000_000, strict=True)


def web_error(data: WebError, actor_id: str, key: UUID):
    try:
        frames = []
        # Never trust a client-supplied filename as free text. Only this release's static assets qualify.
        if data.asset and data.line and (settings().web_root / "assets" / data.asset).is_file():
            frame = {"filename": "assets/" + data.asset, "lineno": data.line, "in_app": True}
            if data.column:
                frame["colno"] = data.column
            frames.append(frame)
        operation = data.source
        if not frames and data.source == "window":
            if data.asset and data.line:
                operation = "window/unmatched_asset"
            elif data.script_context:
                operation = f"window/{data.script_context}"
        _send("web", data.kind, frames, operation=operation, key=(actor_id, key))
    except Exception:
        log.warning("sentry_event_dropped")


class WorkerError(Input):
    phase: Literal["import", "loop", "renew"]
    kind: Literal[
        "OSError", "TimeoutError", "ValueError", "TypeError", "KeyError", "HTTPError", "Exception",
        "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout",
        "ConnectError", "ReadError", "WriteError", "RemoteProtocolError", "HTTPStatusError",
    ]
    line: int = Field(ge=1, le=100_000, strict=True)


def worker_error(data: WorkerError):
    try:
        frames = [{"filename": "knowledgecenter/worker.py", "lineno": data.line, "in_app": True}]
        _send("worker", data.kind, frames, operation=data.phase, key=(data.phase, data.kind, data.line))
    except Exception:
        log.warning("sentry_event_dropped")


def smoke_test():
    """Send exactly one synthetic event from the CLI. An SDK event ID alone is not an HTTP receipt."""
    with reporting(settings()) as client:
        if not client:
            raise SystemExit("Sentry is disabled or not configured correctly.")
        transport = client.transport
        event_id = _send("smoke", "TroveDeckIntegrationCheck", [], operation="synthetic")
        client.flush(timeout=8)
        if not event_id or not transport.accepted:
            raise SystemExit("No Sentry acceptance confirmed. Check Issues before trying again.")
        print(f"Sentry accepted synthetic event {event_id}. Verify it in Issues.")
