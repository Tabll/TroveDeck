"""Private image inputs: real raster decoding, ownership, retry and provider contracts."""

import base64
import json
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image, PngImagePlugin
from sqlalchemy import func, select
from test_assistant import begin, connection, post, response, scripted, wait_run

from knowledgecenter import assistant_config as catalog
from knowledgecenter import assistant_images as images
from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantImage, AssistantRun, User, now


def png(size=(32, 20), color="red"):
    buffer = BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("private-metadata", "must-not-leave-upload")
    Image.new("RGB", size, color).save(buffer, "PNG", pnginfo=metadata)
    return buffer.getvalue()


def upload(client, raw=None, image_id=None):
    return client.put(
        "/api/v1/assistant/images/" + (image_id or str(uuid4())),
        content=raw or png(),
        headers={"content-type": "image/png", "x-file-name": "test.png"},
    )


def test_upload_normalization_idempotency_expiry_and_draft_cleanup(client, user):
    image_id, raw = str(uuid4()), png((3000, 2000))
    first = upload(client, raw, image_id)
    assert first.status_code == 200, first.text
    item = first.json()
    assert item["width"] == 2048 and item["height"] <= 2048
    assert upload(client, raw, image_id).json() == item
    assert upload(client, png(color="blue"), image_id).status_code == 409
    read = client.get(item["url"])
    assert read.status_code == 200 and "no-store" in read.headers["cache-control"]
    assert read.headers["x-content-type-options"] == "nosniff"
    with Image.open(BytesIO(read.content)) as raster:
        assert raster.info == {}
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(AssistantImage)) == 1
        db.get(AssistantImage, image_id).created_at = now() - timedelta(hours=25)
    assert client.get(item["url"]).status_code == 404
    assert upload(client).status_code == 200
    with transaction() as db:
        assert db.get(AssistantImage, image_id) is None
    assert client.delete(item["url"]).json() == {"removed": True}


@pytest.mark.parametrize("raw", [b"<svg onload='alert(1)'></svg>", b"not an image", b"\x89PNG\r\n\x1a\n"])
def test_reject_non_raster_and_corrupt_images(client, user, raw):
    assert upload(client, raw).status_code == 422
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(AssistantImage)) == 0


def test_reject_large_animated_and_pixel_bomb_uploads(client, user, monkeypatch):
    assert upload(client, b"x" * (images.MAX_UPLOAD + 1)).status_code == 413
    buffer = BytesIO()
    Image.new("RGB", (20, 20), "red").save(
        buffer, "GIF", save_all=True, append_images=[Image.new("RGB", (20, 20), "blue")], duration=200, loop=0
    )
    assert upload(client, buffer.getvalue()).json()["error"]["code"] == "image_animation"
    monkeypatch.setattr(images, "MAX_PIXELS", 100)
    assert upload(client).json()["error"]["code"] == "image_dimensions"


def test_image_owner_csrf_capability_and_empty_prompt_validation(client, user, monkeypatch):
    monkeypatch.setattr(runtime, "launch", lambda _: None)
    item = upload(client).json()
    model = connection(client)
    conv = post(client, "conversations", {"id": str(uuid4())})
    payload = {
        "conversation_id": conv["id"],
        "connection_id": model["id"],
        "prompt": "",
        "image_ids": [item["id"]],
    }
    result = client.post("/api/v1/assistant/runs", json=payload, headers={"Idempotency-Key": str(uuid4())})
    assert result.json()["error"]["code"] == "model_no_images"
    assert client.post("/api/v1/assistant/runs", json={**payload, "image_ids": []}).status_code == 422
    assert (
        client.post("/api/v1/assistant/runs", json={**payload, "image_ids": [item["id"]] * 2}).status_code
        == 422
    )
    with transaction() as db:
        assert db.get(AssistantImage, item["id"]).run_id is None
    owner_headers = dict(client.headers)
    client.headers.pop("X-CSRF-Token")
    assert upload(client).status_code == 403
    client.headers.update(owner_headers)
    other = create_user("image-other", "synthetic-other-password")
    with transaction() as db:
        db.get(User, other).is_admin = False
    login = client.post(
        "/api/v1/auth/login", json={"username": "image-other", "password": "synthetic-other-password"}
    )
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert client.get(item["url"]).status_code == 404
    assert upload(client, image_id=item["id"]).status_code == 404
    assert client.delete(item["url"]).status_code == 200
    mine = post(client, "conversations", {"id": str(uuid4())})
    vision = catalog.save_connection(
        Actor(user, "user:" + user, admin=True),
        catalog.ConnectionInput(
            name="Vision",
            kind="model",
            protocol="responses",
            endpoint="https://example.org/v1",
            model="vision",
            supports_images=True,
            enabled=True,
        ),
        key=str(uuid4()),
    )
    result = client.post(
        "/api/v1/assistant/runs",
        json={**payload, "connection_id": vision["id"], "conversation_id": mine["id"]},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 404
    with transaction() as db:
        assert db.get(AssistantImage, item["id"]).run_id is None
    client.cookies.clear()
    assert client.get(item["url"]).status_code == 401


def test_image_run_retry_history_and_switch_to_text_model(client, user, monkeypatch):
    requests = scripted(monkeypatch, [response("已收到图片"), response("记得图片"), response("只用文字")])
    model = connection(client, supports_images=True)
    item, key = upload(client).json(), str(uuid4())
    run = begin(client, model, prompt="", image_ids=[item["id"]], key=key)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert done["connection_id"] == model["id"]
    assert done["images"][0]["url"] == item["url"]
    assert "data:image" not in json.dumps(done)
    again = begin(client, model, prompt="", image_ids=[item["id"]], key=key, conv=run["conversation_id"])
    assert again["id"] == run["id"] and len(requests) == 1
    assert client.delete(item["url"]).status_code == 409
    follow = begin(client, model, prompt="刚才的图片是什么？", conv=run["conversation_id"])
    assert wait_run(client, follow["id"])["state"] == "completed"
    for request in requests:
        block = next(m for m in request["history"] if m.get("images"))
        assert base64.b64decode(block["images"][0]["data"]) == client.get(item["url"]).content
    text_model = connection(client, name="Text only")
    third = begin(client, text_model, conv=run["conversation_id"])
    assert wait_run(client, third["id"])["state"] == "completed"
    assert not any(m.get("images") for m in requests[2]["history"])
    assert any("当前模型不支持读取图片" in m.get("content", "") for m in requests[2]["history"])
    assert "当前模型不支持图片" in client.get(f"/api/v1/assistant/runs/{third['id']}/events").text
    with transaction() as db:
        stored = db.get(AssistantRun, run["id"])
        assert stored.context[0]["image_ids"] == [item["id"]]
        assert "data:image" not in json.dumps(stored.context)
        assert stored.images[0]["size"] > 0


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
def test_multimodal_provider_request_shapes(protocol):
    encoded = base64.b64encode(png()).decode()
    c = {"id": "model", "protocol": protocol, "config": {"model": "synthetic", "max_output_tokens": 4096}}
    history = [
        {"role": "user", "content": "看看图", "images": [{"mime": "image/png", "data": encoded}]},
        {"role": "assistant", "content": "收到", "tool_calls": []},
        {"role": "user", "content": "继续"},
    ]
    body = providers.request_body(c, history, [], "default")
    messages = body["input"] if protocol == "responses" else body["messages"]
    content = next(m["content"] for m in messages if m["role"] == "user")
    if protocol == "responses":
        assert content[1] == {
            "type": "input_image",
            "image_url": "data:image/png;base64," + encoded,
            "detail": "auto",
        }
    elif protocol == "chat_completions":
        assert content[1]["image_url"]["url"] == "data:image/png;base64," + encoded
    else:
        assert content[0] == {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": encoded},
        }
    assert messages[-1]["content"] == (
        [{"type": "text", "text": "继续"}] if protocol == "anthropic" else "继续"
    )


def test_claim_transaction_rolls_back_and_rejects_cross_conversation_context(client, user, monkeypatch):
    monkeypatch.setattr(runtime, "launch", lambda _: None)
    model = connection(client, supports_images=True)
    first, second = upload(client).json(), upload(client).json()
    run = begin(client, model, image_ids=[first["id"]])
    runtime.finish_run(run["id"], "completed")
    payload = {
        "conversation_id": run["conversation_id"],
        "connection_id": model["id"],
        "prompt": "图片",
        "image_ids": [second["id"], first["id"]],
    }
    assert (
        client.post(
            "/api/v1/assistant/runs", json=payload, headers={"Idempotency-Key": str(uuid4())}
        ).status_code
        == 409
    )
    with transaction() as db:
        assert db.get(AssistantImage, second["id"]).run_id is None
        assert db.scalar(select(func.count()).select_from(AssistantRun)) == 1
    another = begin(client, model, image_ids=[second["id"]])
    with transaction() as db:
        row = db.get(AssistantRun, another["id"])
        with pytest.raises(Problem):
            images.hydrate_history(
                db, row, [{"role": "user", "content": "", "image_ids": [first["id"]]}], supports_images=True
            )
    runtime.finish_run(another["id"], "completed")


def test_context_image_limit_keeps_complete_turns(client, user, monkeypatch):
    scripted(monkeypatch, [response(), response(), response()])
    model = connection(client, supports_images=True)
    first = begin(client, model, image_ids=[upload(client).json()["id"]])
    wait_run(client, first["id"])
    second = begin(client, model, image_ids=[upload(client).json()["id"]], conv=first["conversation_id"])
    wait_run(client, second["id"])
    monkeypatch.setattr(images, "MAX_CONTEXT_IMAGES", 1)
    third = begin(client, model, conv=first["conversation_id"])
    wait_run(client, third["id"])
    stream = client.get(f"/api/v1/assistant/runs/{third['id']}/events").text
    assert "最近的完整对话轮次" in stream
