import json
from collections import OrderedDict, deque
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from knowledgecenter import app, auth, error_reporting, mcp_server, worker
from knowledgecenter.common import Problem
from knowledgecenter.config import Settings, settings

DSN = "https://synthetic@example.invalid/9"
WEB_PATH = "/api/v1/diagnostics/web-error"


def dev_settings(**values):
    return Settings(_env_file=None, environment="development", sentry_dsn=DSN, **values)


@pytest.fixture
def events(client, monkeypatch):
    # Intercept after the SDK has serialized each event, before the HTTP worker can start.
    result = []

    def collect(self, envelope):
        assert set(envelope.headers) == {"event_id", "sent_at"}
        assert len(envelope.items) == 1 and envelope.items[0].type == "event"
        result.append(json.loads(envelope.items[0].get_bytes()))

    monkeypatch.setattr(error_reporting._Transport, "capture_envelope", collect)
    monkeypatch.setattr(error_reporting, "_recent", {"service": deque(), "web": deque()})
    monkeypatch.setattr(app, "_web_error_attempts", OrderedDict())
    with error_reporting.reporting(dev_settings(sentry_release="trovedeck@build-1")) as sdk:
        assert sdk and sdk.integrations == {} and sdk.spotlight is None
        yield result


@pytest.mark.parametrize(
    "environment,component", [("test", "service"), ("restore", "service"), ("development", "worker")]
)
def test_reporting_fences_and_private_config(environment, component, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", DSN)
    config = Settings(_env_file=None, environment=environment, component=component, sentry_dsn=DSN)
    assert DSN not in repr(config) and "sentry_dsn" not in config.model_dump()
    with error_reporting.reporting(config):
        assert not error_reporting.enabled()
        assert not error_reporting.capture(RuntimeError("private"), "service")
    disabled = Settings(_env_file=None, environment="development", sentry_dsn="")
    assert not error_reporting._make_client(disabled)


@pytest.mark.parametrize(
    "dsn",
    [
        "bad",
        "http://synthetic@example.invalid/3",
        DSN + "?key=private",
        "https://key:private@example.invalid/9",
        "https://example.invalid/3",
    ],
)
def test_invalid_configuration_is_inert_and_never_logged(dsn, caplog):
    config = Settings(_env_file=None, environment="development", sentry_dsn=dsn)
    assert not error_reporting._make_client(config)
    assert "sentry_configuration_invalid" in caplog.text and dsn not in caplog.text


def test_disabled_reporting_advertises_no_endpoint(client, user):
    assert client.get("/api/v1/auth/me").json()["error_reporting"] is False
    assert client.post(WEB_PATH, json={}).status_code == 404
    with pytest.raises(SystemExit, match="disabled"):
        error_reporting.smoke_test()


def test_lifecycle_failure_does_not_mask_original_error(monkeypatch):
    events = []
    monkeypatch.setattr(error_reporting._Transport, "capture_envelope", lambda self, item: events.append(item))
    with pytest.raises(RuntimeError, match="startup"):
        with error_reporting.reporting(dev_settings()):
            raise RuntimeError("private-startup-failure")
    assert not error_reporting.enabled()
    assert len(events) == 1 and b"private-" not in events[0].serialize()


def test_http_failure_is_correlated_but_user_data_never_reaches_sdk(client, user, events, monkeypatch):
    class TestError(RuntimeError):
        def __str__(self):
            raise AssertionError("Exception messages must not be formatted")

    def fail(*args, **kwargs):
        raise TestError("private-content") from ValueError("private-cause")

    monkeypatch.setattr(app, "invoke", fail)
    transport = TestClient(app.app, raise_server_exceptions=False, cookies=client.cookies)
    response = transport.get(
        "/api/v1/todos/private-item?params=private-content",
        headers={"X-Forwarded-For": "192.0.2.11", "Authorization": "Bearer private-auth"},
    )
    assert response.status_code == 500
    request_id = response.json()["request_id"]
    assert len(events) == 1
    event = events[0]
    assert event["event_id"] == UUID(request_id).hex
    assert event["transaction"] == "/api/v1/todos/{item_id}"
    assert event["environment"] == "development" and event["release"] == "trovedeck@build-1"
    assert event["tags"]["request_id"] == request_id and event["tags"]["component"] == "service"
    assert event["tags"]["status"] == "500"
    assert event["server_name"] == "kb-service"
    assert not {"user", "request", "breadcrumbs", "extra", "contexts", "modules", "threads"} & event.keys()
    (exception,) = event["exception"]["values"]
    assert exception["type"] == "TestError"
    frame = exception["stacktrace"]["frames"][-1]
    assert set(frame) == {"filename", "function", "lineno", "in_app"}
    assert frame["filename"] == "knowledgecenter/app.py" and frame["function"] == "todo_item"
    raw = json.dumps(event)
    for value in (
        "private-",
        DSN,
        user,
        "192.0.2.11",
        "kc_session",
        client.cookies["kc_session"],
        "testserver",
    ):
        assert value not in raw


def test_special_alert_serialization_and_deduplication(events):
    codes = ["special_failed", "special_acceptance_required"]
    for code in [*codes, "special_failed", "special_failed:private-content"]:
        error_reporting.backup_alert(code)
    assert [e["transaction"] for e in events] == codes
    assert "private-content" not in json.dumps(events)
    for event in events:
        assert event["tags"] == {"component": "service"}
        exc, = event["exception"]["values"]
        assert exc["type"] == "BackupAlert" and "stacktrace" not in exc


def test_handled_server_problem_and_expected_client_errors(client, user, events, monkeypatch):
    assert client.get("/api/v1/todos/missing").status_code == 404
    assert client.get("/api/v1/todos?limit=invalid").status_code == 422
    assert not events

    def unavailable(*args, **kwargs):
        raise Problem("private-code", "private-message", 503, data="private-details")

    monkeypatch.setattr(app, "invoke", unavailable)
    response = client.get("/api/v1/todos")
    assert response.status_code == 503
    assert events[0]["tags"]["status"] == "503"
    assert events[0]["tags"]["request_id"] == response.json()["request_id"]
    assert "private-" not in json.dumps(events)


def test_web_reporting_requires_session_csrf_and_known_assets(client, user, events, monkeypatch, tmp_path):
    monkeypatch.setattr(settings(), "web_root", tmp_path)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/main-hash.js").touch()
    assert client.get("/api/v1/auth/me").json()["error_reporting"] is True
    data = {"source": "vue", "kind": "TypeError", "asset": "main-hash.js", "line": 3, "column": 4}
    headers = {"Idempotency-Key": str(uuid4())}
    assert TestClient(app.app).post(WEB_PATH, json=data, headers=headers).status_code == 401
    assert (
        client.post(WEB_PATH, json=data, headers={**headers, "Origin": "https://wrong.invalid"}).status_code
        == 403
    )
    assert client.post(WEB_PATH, json=data, headers={**headers, "X-CSRF-Token": "bad"}).status_code == 403
    assert client.post(WEB_PATH, json=data).status_code == 422
    assert client.post(WEB_PATH, content=b"{}", headers=headers).status_code == 415
    assert client.post(WEB_PATH, json={"stack": "x" * 1024}, headers=headers).status_code == 413
    for invalid in (
        {"kind": "private-name"},
        {"asset": "../private.js"},
        {"line": True},
        {"column": -1},
        {"message": "private-body"},
        {"source": "worker"},
    ):
        assert client.post(WEB_PATH, json={**data, **invalid}, headers=headers).status_code == 422
    assert not events
    for _ in range(2):
        assert client.post(WEB_PATH, json=data, headers=headers).status_code == 204
    assert len(events) == 1
    event = events[0]
    assert event["platform"] == "javascript" and event["tags"] == {"component": "web"}
    assert event["exception"]["values"][0]["stacktrace"]["frames"] == [
        {"filename": "assets/main-hash.js", "lineno": 3, "colno": 4, "in_app": True}
    ]
    data["asset"] = "private-unpublished.js"
    for _ in range(8):
        assert client.post(WEB_PATH, json=data, headers={"Idempotency-Key": str(uuid4())}).status_code == 204
    assert client.post(WEB_PATH, json=data, headers=headers).status_code == 429
    assert "private-" not in json.dumps(events) and user not in json.dumps(events)


def test_web_diagnostics_cannot_evict_login_attempts(client, user, events, monkeypatch):
    monkeypatch.setattr(auth, "attempts", OrderedDict())
    monkeypatch.setattr(auth, "MAX_ATTEMPT_KEYS", 1)
    auth.rate_limit("name:example")
    data = {"source": "window", "kind": "Error"}
    assert client.post(WEB_PATH, json=data, headers={"Idempotency-Key": str(uuid4())}).status_code == 204
    assert list(auth.attempts) == ["name:example"]
    assert len(app._web_error_attempts) == 1
    with pytest.raises(Problem, match="尝试次数过多"):
        auth.rate_limit("name:example", maximum=1)


def test_worker_relay_authentication_and_minimal_payload(client, events, tmp_path, monkeypatch):
    token_file = tmp_path / "worker-token"
    token_file.write_text("synthetic-private-worker")
    monkeypatch.setattr(settings(), "worker_token_file", token_file)
    url = "/internal/v1/worker-error"
    data = {"kind": "OSError", "phase": "import", "line": 21}
    headers = {"Authorization": "Bearer synthetic-private-worker"}
    assert client.post(url, json=data).status_code == 403
    assert client.post(url, json={**data, "path": "private-file"}, headers=headers).status_code == 422
    for _ in range(2):
        assert client.post(url, json=data, headers=headers).status_code == 200
    assert len(events) == 1 and events[0]["tags"]["component"] == "worker"
    assert "private-" not in json.dumps(events)


def test_worker_relay_is_best_effort_and_never_forwards_internal_errors(monkeypatch):
    calls = []

    def failed_relay(path, data):
        calls.append((path, data))
        raise httpx.ConnectError("offline")

    def unavailable(_):
        raise OSError("private-file")

    monkeypatch.setattr(worker, "call", failed_relay)
    monkeypatch.setenv("KB_SENTRY_RELAY", "enabled")
    monkeypatch.setattr(worker.shutil, "disk_usage", unavailable)
    try:
        worker.pressure()
    except OSError as error:
        worker.report_failure(error, "loop")
        assert not calls  # test environment
        monkeypatch.setattr(settings(), "environment", "development")
        worker.report_failure(Problem("already_reported", "private", 503), "loop")
        worker.report_failure(error, "loop")
        monkeypatch.delenv("KB_SENTRY_RELAY")
        worker.report_failure(error, "loop")
    assert len(calls) == 1
    path, data = calls[0]
    assert path == "worker-error" and data == {"kind": "OSError", "phase": "loop", "line": data["line"]}
    assert data["line"] > 0


async def test_mcp_handled_failure_does_not_send_arguments(events, monkeypatch):
    def fail(*args):
        raise RuntimeError("private-message")

    monkeypatch.setattr(mcp_server, "token_actor", fail)
    context = SimpleNamespace(request=SimpleNamespace(headers={"authorization": "Bearer private-token"}))
    params = SimpleNamespace(name="kb_search", arguments={"query": "private-search"})
    response = await mcp_server.call_tool(context, params)
    assert response.is_error and response.structured_content["error"]["code"] == "internal_error"
    assert len(events) == 1 and events[0]["tags"]["component"] == "mcp"
    assert "private-" not in json.dumps(events)


def test_bounded_reporting_and_sdk_failure_do_not_impact_business(events, monkeypatch):
    for _ in range(65):
        error_reporting.capture(RuntimeError("private"), "scheduler")
    assert len(events) == 60
    error_reporting.web_error(error_reporting.WebError(source="window", kind="Error"), "private", uuid4())
    assert len(events) == 61

    def fail(*args):
        raise OSError("offline")

    monkeypatch.setattr(error_reporting._client, "capture_event", fail)
    error_reporting._recent["service"].clear()
    assert error_reporting.capture(RuntimeError("private"), "scheduler") is None
    assert len(events) == 61


@pytest.mark.parametrize("status", [200, 307, 429, 500])
def test_smoke_requires_real_http_acceptance(monkeypatch, capsys, caplog, status):
    calls = []

    def request(self, method, endpoint_type, body, headers):
        calls.append((method, headers["Content-Type"]))
        return SimpleNamespace(status=status, headers={}, data=b"private-response", close=lambda: None)

    monkeypatch.setattr(error_reporting._Transport, "_request", request)
    monkeypatch.setattr(error_reporting, "settings", dev_settings)
    if status == 200:
        error_reporting.smoke_test()
        assert "accepted synthetic event" in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit, match="No Sentry acceptance"):
            error_reporting.smoke_test()
    assert calls == [("POST", "application/x-sentry-envelope")]
    assert not error_reporting.enabled()
    assert "private-response" not in caplog.text


def test_window_context_must_be_bounded_and_cannot_supply_filename(client, user, events, monkeypatch, tmp_path):
    monkeypatch.setattr(settings(), "web_root", tmp_path)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/view.js").touch()

    def report(**values):
        return client.post(
            WEB_PATH,
            json={"source": "window", "kind": "Error", **values},
            headers={"Idempotency-Key": str(uuid4())},
        ).status_code

    assert report(script_context="https://private-host.invalid/") == 422
    assert report() == 204  # Older clients.
    for label in ("external", "extension", "same_origin", "unknown"):
        assert report(script_context=label) == 204
    assert report(asset="private-missing.js", line=88, script_context="external") == 204
    assert report(asset="view.js", line=7) == 204
    assert [event["transaction"] for event in events] == [
        "window", "window/external", "window/extension", "window/same_origin",
        "window/unknown", "window/unmatched_asset", "window",
    ]
    assert events[-1]["exception"]["values"][0]["stacktrace"]["frames"] == [
        {"filename": "assets/view.js", "lineno": 7, "in_app": True}
    ]
    assert "private-" not in json.dumps(events)


@pytest.mark.parametrize("failure", [
    httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout,
    httpx.ConnectError, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError,
])
def test_worker_network_error_keeps_only_a_known_type(failure, monkeypatch):
    calls = []

    def fail(_):
        raise failure("private-text", request=httpx.Request("GET", "https://private-host.invalid/"))

    monkeypatch.setenv("KB_SENTRY_RELAY", "enabled")
    monkeypatch.setattr(settings(), "environment", "development")
    monkeypatch.setattr(worker.shutil, "disk_usage", fail)
    monkeypatch.setattr(worker, "call", lambda path, data: calls.append((path, data)))
    with pytest.raises(failure) as exc:
        worker.pressure()
    worker.report_failure(exc.value, "loop")
    (call,) = calls
    path, fields = call
    assert path == "worker-error"
    assert set(fields) == {"kind", "phase", "line"} and fields["line"] > 0
    assert error_reporting.WorkerError(**fields).kind == failure.__name__
    assert "private-" not in json.dumps(fields)


@pytest.mark.parametrize("phase", ["startup", "serving", "shutdown"])
def test_lifecycle_preserves_group_and_stage_without_messages(monkeypatch, phase):
    import asyncio
    from contextlib import asynccontextmanager

    captured = []
    group = ExceptionGroup("private-group", [TimeoutError("private-detail")])

    @asynccontextmanager
    async def fake_runtime(_):
        if phase == "startup":
            raise group
        yield
        if phase == "shutdown":
            raise group

    async def exercise():
        async with app.lifespan(app.app):
            if phase == "serving":
                raise group

    monkeypatch.setattr(app, "runtime", fake_runtime)
    monkeypatch.setattr(app, "settings", dev_settings)
    monkeypatch.setattr(error_reporting, "_recent", {"service": deque(), "web": deque()})
    monkeypatch.setattr(
        error_reporting._Transport, "capture_envelope",
        lambda self, env: captured.append(json.loads(env.items[0].get_bytes())),
    )
    with pytest.raises(ExceptionGroup) as caught:
        asyncio.run(exercise())
    assert caught.value is group
    assert len(captured) == 1
    assert captured[0]["transaction"] == phase
    assert "private-" not in json.dumps(captured)
