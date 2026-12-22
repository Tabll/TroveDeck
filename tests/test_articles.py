"""Rich articles: content safety, public image transport and versioned original writes."""

import base64
import hashlib
import io
import socket
from uuid import uuid4

import httpx
import pytest
from PIL import Image

from knowledgecenter.actions import invoke
from knowledgecenter.article_content import (
    clean_html,
    image_data,
    pack_article,
    unpack_article,
    validate_image_url,
)
from knowledgecenter.article_images import download_image, public_target
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import Library, Revision


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (16, 12), (30, 80, 100)).save(buffer, "PNG")
    return buffer.getvalue()


def payload(library, **changes):
    return {
        "library_id": library,
        "title": "合成图文笔记",
        "source_url": "https://example.org/article",
        "body": '<h2>标题</h2><p style="color:#975b3e;text-align:center"><strong>图文正文</strong></p>'
        + f'<img alt="合成图片" src="{image_data(png())}">'
        + "<table><tr><th>事项</th><th>状态</th></tr><tr><td>归档</td><td>完成</td></tr></table>",
        "format": "html",
        **changes,
    }


def test_rich_html_roundtrip_preserves_typography_and_inert_images():
    source = payload("example")
    raw = pack_article(source["title"], source["source_url"], source["body"])
    result = unpack_article(raw, "filename.html")
    assert result["title"] == source["title"] and result["source_url"] == source["source_url"]
    assert all(
        token in result["body"]
        for token in ["<h2>", "<strong>", "<table>", "#975b3e", "text-align:center", image_data(png())]
    )
    hostile = '<script>alert(1)</script><svg onload="alert(2)"></svg><iframe src="https://example.org"></iframe><form>secret form</form><a href="javascript:alert(3)" onclick="evil()">safe text</a><p style="position:fixed;background-image:url(https://example.org/track)">正文</p><a href="http://[">broken</a>'
    cleaned = clean_html(hostile)
    assert "safe text" in cleaned and "正文" in cleaned
    assert all(
        token not in cleaned
        for token in ["script", "svg", "iframe", "secret form", "javascript", "onclick", "url(", "position:"]
    )
    assert (
        "图片未归档" in unpack_article(b'<p>old</p><img src="https://example.org/image.png">', "old")["body"]
    )


@pytest.mark.parametrize(
    "source",
    [
        "https://example.org/image.png",
        "data:image/svg+xml;base64,PHN2Zz4=",
        "data:image/png;base64,abcd",
        "data:image/png;base64,!!!!",
        "data:image/jpeg;base64," + base64.b64encode(png()).decode(),
    ],
)
def test_unarchived_or_invalid_images_cannot_be_saved(source):
    with pytest.raises(Problem):
        clean_html(f'<p>body</p><img src="{source}">')


def test_image_and_article_bounds(monkeypatch):
    with pytest.raises(Problem, match="24"):
        clean_html('<img src="' + image_data(png()) + '">' + ("<img>" * 24))
    with pytest.raises(Problem) as pending:
        clean_html(f'<img data-pending-id="unfinished" src="{image_data(png())}">')
    assert pending.value.code == "image_not_archived"
    monkeypatch.setattr("knowledgecenter.article_content.IMAGE_MAX_PIXELS", 10)
    with pytest.raises(Problem) as pixels:
        validate_image_url(image_data(png()))
    assert pixels.value.code == "unsupported_image"


@pytest.mark.parametrize(
    "url,address",
    [
        ("http://localhost/p.png", "127.0.0.1"),
        ("http://nas.local/p.png", "192.168.1.1"),
        ("http://127.0.0.1/p.png", "127.0.0.1"),
        ("https://public.example/p.png", "10.0.0.1"),
        ("http://2130706433/p.png", "127.0.0.1"),
        ("http://[::ffff:127.0.0.1]/p.png", "::ffff:127.0.0.1"),
        ("http://169.254.169.254/p.png", "169.254.169.254"),
        ("file:///tmp/p.png", "8.8.8.8"),
        ("https://user:pass@example.org/p.png", "8.8.8.8"),
        ("https://example.org:8000/p.png", "8.8.8.8"),
    ],
)
def test_image_fetch_rejects_private_and_credentialed_targets(monkeypatch, url, address):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]
    )
    with pytest.raises(Problem):
        public_target(url)


def test_image_fetch_pins_dns_revalidates_redirects_and_never_forwards_cookies(monkeypatch):
    real_client = httpx.Client
    requests = []

    def resolve(host, *args):
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("127.0.0.1" if host == "private.example" else "93.184.215.14", 443),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)

    def handler(request):
        requests.append(request)
        assert request.url.host == "93.184.215.14"
        assert request.headers["host"] == "public.example"
        assert request.extensions["sni_hostname"] == "public.example"
        assert "cookie" not in request.headers and "authorization" not in request.headers
        if len(requests) == 1:
            return httpx.Response(
                302,
                headers={
                    "location": "https://public.example/next",
                    "set-cookie": "tracking=1; Domain=public.example",
                },
            )
        return httpx.Response(200, stream=httpx.ByteStream(png()))

    def factory(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        assert kwargs["limits"].max_keepalive_connections == 0
        return real_client(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr("knowledgecenter.article_images.httpx.Client", factory)
    assert download_image("https://public.example/picture") == image_data(png())
    assert len(requests) == 2
    requests.clear()

    def hostile(request):
        requests.append(request)
        return httpx.Response(302, headers={"location": "https://private.example/internal"})

    monkeypatch.setattr(
        "knowledgecenter.article_images.httpx.Client",
        lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(hostile)),
    )
    with pytest.raises(Problem) as blocked:
        download_image("https://public.example/picture")
    assert blocked.value.code == "unsafe_image_url" and len(requests) == 1


def test_image_fetch_rejects_mixed_dns_and_oversized_response(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ["93.184.215.14", "127.0.0.1"]
        ],
    )
    with pytest.raises(Problem):
        public_target("https://public.example/p.png")
    real_client = httpx.Client
    monkeypatch.setattr(
        "knowledgecenter.article_images.public_target", lambda value: (httpx.URL(value), "93.184.215.14")
    )
    monkeypatch.setattr("knowledgecenter.article_images.IMAGE_MAX_BYTES", 8)
    monkeypatch.setattr(
        "knowledgecenter.article_images.httpx.Client",
        lambda **kwargs: real_client(
            **kwargs,
            transport=httpx.MockTransport(lambda req: httpx.Response(200, stream=httpx.ByteStream(png()))),
        ),
    )
    with pytest.raises(Problem) as too_large:
        download_image("https://public.example/p.png")
    assert too_large.value.code == "image_too_large"


def test_create_edit_conflict_replay_and_historical_read(client, call, read):
    library = read("kb_list_libraries")["items"][0]["id"]
    source = payload(library)
    first = call("kb_create_article", source, key="article-create").json()
    assert call("kb_create_article", source, key="article-create").json()["id"] == first["id"]
    old = client.get(f"/api/v1/documents/{first['id']}/original", params={"current": True})
    assert old.status_code == 200 and ".html" in old.headers["content-disposition"]
    article = read("kb_read_article", {"document_id": first["id"]})
    assert article["status"] == "queued" and article["is_current"] and image_data(png()) in article["body"]
    revision = "a" * 64
    with transaction() as db:
        lib = db.get(Library, library)
        directory = lib.directory
        db.add(
            Revision(
                document_id=first["id"],
                revision=revision,
                content_hash=first["content_hash"],
                parser_version="test",
                model_revision="test",
                chunk_count=1,
            )
        )
    update = {k: v for k, v in source.items() if k != "library_id"}
    update.update(
        document_id=first["id"], expected_hash=first["content_hash"], body=source["body"] + "<p>继续编辑</p>"
    )
    second = call("kb_update_article", update, key="article-update").json()
    assert second["id"] == first["id"] and second["content_hash"] != first["content_hash"]
    assert call("kb_update_article", update, key="article-update").json() == second
    stale = call("kb_update_article", {**update, "body": "<p>旧页面覆盖</p>"}, ok=False)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "version_conflict"
    assert "继续编辑" in read("kb_read_article", {"document_id": first["id"]})["body"]
    previous = read("kb_read_article", {"document_id": first["id"], "revision": revision})
    assert (
        not previous["is_current"]
        and "继续编辑" not in previous["body"]
        and image_data(png()) in previous["body"]
    )
    archived = settings().source_root / directory / ".versions" / first["content_hash"] / "original"
    assert archived.read_bytes() == old.content
    download = client.get(f"/api/v1/documents/{first['id']}/original", params={"revision": revision})
    assert download.content == old.content


def test_article_permissions_image_authentication_and_mcp_boundary(client, call, read, user, monkeypatch):
    from knowledgecenter.cli import create_user

    library = read("kb_list_libraries")["items"][0]["id"]
    doc = call("kb_create_article", payload(library)).json()
    outsider = create_user("article-outsider", "synthetic-article-password")
    for action, data in [
        ("kb_read_article", {"document_id": doc["id"]}),
        ("kb_create_article", payload(library)),
    ]:
        with pytest.raises(Problem):
            with transaction() as db:
                invoke(db, Actor(outsider, "user:" + outsider), action, data, str(uuid4()))
    with pytest.raises(Problem) as mcp:
        with transaction() as db:
            invoke(
                db,
                Actor(user, "client:article", kind="ai", scopes={"kb:read": [library]}),
                "kb_read_article",
                {"document_id": doc["id"]},
            )
    assert mcp.value.status == 403
    imported = client.post(f"/api/v1/libraries/{library}/article-images", json={"source": image_data(png())})
    assert imported.status_code == 200 and imported.json()["data_url"] == image_data(png())
    denied = client.post(
        "/api/v1/libraries/missing/article-images", json={"source": "https://example.org/x.png"}
    )
    assert denied.status_code == 404
    client.cookies.clear()
    assert (
        client.post(
            f"/api/v1/libraries/{library}/article-images", json={"source": image_data(png())}
        ).status_code
        == 401
    )


def test_legacy_markdown_edit_and_unknown_write_reconciliation(client, call, read, monkeypatch):
    library = read("kb_list_libraries")["items"][0]["id"]
    legacy = "# 旧文章\n\n来源：https://example.org/old\n\n正文\n"
    doc = client.post(
        f"/api/v1/libraries/{library}/upload",
        files={"file": ("旧文章.md", legacy.encode())},
        headers={"Idempotency-Key": str(uuid4())},
    ).json()
    article = read("kb_read_article", {"document_id": doc["id"]})
    assert article["format"] == "markdown" and article["body"] == legacy and article["title"] == "旧文章"
    update = {
        "document_id": doc["id"],
        "expected_hash": doc["content_hash"],
        "title": "旧文章",
        "body": legacy.replace("正文", "新版正文"),
        "source_url": article["source_url"],
        "format": "markdown",
    }
    from knowledgecenter import articles

    real_ingest = articles.ingest_path

    def fail_after_file(*args, **kwargs):
        raise OSError("synthetic database interruption")

    monkeypatch.setattr(articles, "ingest_path", fail_after_file)
    failed = call("kb_update_article", update, key="unknown-save", ok=False)
    assert failed.status_code == 503
    monkeypatch.setattr(articles, "ingest_path", real_ingest)
    replay = call("kb_update_article", update, key="unknown-save").json()
    assert replay["id"] == doc["id"] and replay["content_hash"] != doc["content_hash"]
    assert "新版正文" in read("kb_read_article", {"document_id": doc["id"]})["body"]
    with transaction() as db:
        directory = db.get(Library, library).directory
    archived = (
        settings().source_root
        / directory
        / ".versions"
        / hashlib.sha256(legacy.encode()).hexdigest()
        / "original"
    )
    assert archived.read_bytes() == legacy.encode()
