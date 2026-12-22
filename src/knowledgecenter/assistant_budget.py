"""Reservation estimates, never substituted for provider-reported usage.

Rules reviewed 2026-11-08: OpenAI images-vision and Anthropic vision documentation.
Unknown compatible endpoints use an explicit per-image budget, not base64 size.
"""

import base64
import copy
import json
import math
from io import BytesIO
from urllib.parse import urlsplit

from PIL import Image

from .common import Problem


def image_estimate(connection, image):
    config = connection["config"]
    mode = config.get("image_token_policy", "auto")
    data = image.get("data", "")
    width, height = image.get("width"), image.get("height")
    if not width or not height:
        try:
            with Image.open(BytesIO(base64.b64decode(data, validate=True))) as picture:
                width, height = picture.size
        except Exception:
            raise Problem("image_dimensions", "无法核对图片尺寸，请重新上传", 422) from None
    host, model = urlsplit(connection.get("endpoint", "")).hostname, config.get("model", "")
    base, tile = config.get("image_base_tokens", 85), config.get("image_tile_tokens", 170)
    patch_limit, multiplier = config.get("image_patch_budget", 2500), config.get("image_multiplier", 1.2)
    if mode == "auto":
        mode = "fixed"
        if host == "api.anthropic.com" and connection["protocol"] == "anthropic" and model.startswith("claude-"):
            return math.ceil(min(4784, math.ceil(width / 28) * math.ceil(height / 28)) * 1.1) + 128, "anthropic-patches"
        if host == "api.openai.com" and connection["protocol"] in {"responses", "chat_completions"}:
            if model == "gpt-4o-mini" or model.startswith("gpt-4o-mini-20"):
                mode, base, tile = "tiles", 2833, 5667
            elif model in {"gpt-4o", "gpt-4.1"} or model.startswith(("gpt-4o-20", "gpt-4.1-20")):
                mode, base, tile = "tiles", 85, 170
            elif model == "gpt-5.1" or model.startswith("gpt-5.1-20"):
                mode, base, tile = "tiles", 70, 140
            elif model in {"gpt-6-astra", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4", "gpt-5.2"}:
                # Unresized patch count is a conservative bound across resolution settings.
                mode, patch_limit, multiplier = "patches", 16384, 1.2
    if mode == "bytes":
        return len(data) + 128, mode
    if mode == "tiles":
        scale = min(1, 2048 / max(width, height))
        width, height = width * scale, height * scale
        scale = min(1, 768 / min(width, height))
        tokens = base + tile * math.ceil(width * scale / 512) * math.ceil(height * scale / 512)
    elif mode == "patches":
        tokens = math.ceil(min(patch_limit, math.ceil(width / 32) * math.ceil(height / 32)) * multiplier)
    else:
        tokens = config.get("image_token_budget", 8192)
    return math.ceil(tokens * 1.1) + 128, mode


def reservation_estimate(connection, history, tools, effort):
    from .assistant_providers import request_body
    body = copy.deepcopy(request_body(connection, history, tools, effort))
    # Only replace actual provider image blocks; schemas and arbitrary text remain counted.
    for message in body.get("input", body.get("messages", [])):
        content = message.get("content")
        if isinstance(content, list):
            message["content"] = [
                {"type": item["type"], "image": "[accounted separately]"}
                if item.get("type") in {"input_image", "image_url", "image"} else item
                for item in content
            ]
    text_tokens = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()) + 256
    images = [image for message in history for image in message.get("images", [])]
    estimates = [image_estimate(connection, image) for image in images]
    image_tokens = sum(value for value, _ in estimates)
    output = connection["config"]["max_output_tokens"]
    return {"version": "2026-11-08", "text_tool_tokens": text_tokens, "image_tokens": image_tokens,
        "image_count": len(images), "image_policies": sorted({policy for _, policy in estimates}),
        "output_tokens": output, "total_tokens": text_tokens + image_tokens + output,
        "estimated": True, "notice": "预占为安全估算，含输出预留；实际按供应商回报结算。兼容图片预算由管理员配置。"}
