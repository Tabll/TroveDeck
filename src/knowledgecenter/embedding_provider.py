"""Bounded embedding protocols. Cloud secrets stay inside the main service."""

import asyncio
import math

import httpx

from .assistant_network import client_for
from .common import Problem
from .config import settings

PROTOCOLS = {"openai", "dashscope", "jina"}


def validate_vectors(rows, count, dimensions, *, sparse=False):
    if not isinstance(rows, list) or len(rows) != count:
        raise Problem("embedding_invalid_response", "模型返回的向量数量不匹配", 502)
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise Problem("embedding_invalid_response", "模型向量格式无效", 502)
        vector = row.get("dense")
        if (
            not isinstance(vector, list)
            or len(vector) != dimensions
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in vector)
            or not any(vector)
        ):
            raise Problem("embedding_dimension_mismatch", "向量维度或数值不符合模型配置", 502)
        value = {"dense": vector}
        if sparse:
            values = row.get("sparse", {})
            if not isinstance(values, dict):
                raise Problem("embedding_invalid_response", "模型稀疏向量无效", 502)
            indices, weights = values.get("indices"), values.get("values")
            if (
                not isinstance(indices, list)
                or not isinstance(weights, list)
                or len(indices) != len(weights)
                or any(type(i) is not int or not 0 <= i < 2**32 for i in indices)
                or len(set(indices)) != len(indices)
                or any(type(x) not in (int, float) or not math.isfinite(x) for x in weights)
            ):
                raise Problem("embedding_invalid_response", "模型稀疏向量无效", 502)
            value["sparse"] = values
        result.append(value)
    return result


def usage_fields(value):
    """Retain only counters, never arbitrary upstream strings or echoed content."""
    if not isinstance(value, dict):
        return {}
    names = {
        "prompt_tokens",
        "input_tokens",
        "total_tokens",
        "image_tokens",
        "text_tokens",
        "output_tokens",
        "image_count",
    }
    result = {k: v for k, v in value.items() if k in names and type(v) is int and 0 <= v < 2**63}
    if isinstance(value.get("input_tokens_details"), dict):
        result["input_tokens_details"] = usage_fields(value["input_tokens_details"])
    return result


async def cloud_embed(config, secret, items, purpose):
    protocol = config["protocol"]
    body = {"model": config["model"]}
    task = config.get("query_task" if purpose == "query" else "document_task")
    inputs = [{"image": x["image"]} if x.get("image") else {"text": x["text"]} for x in items]
    if any(x.get("image") for x in inputs) and not config["supports_images"]:
        raise Problem("embedding_images_unsupported", "此检索模型未启用图片", 422)
    if protocol == "dashscope":
        body["input"] = {"contents": inputs}
        body["parameters"] = {"output_type": "dense"}
        if config["send_dimensions"]:
            body["parameters"]["dimension"] = config["dimensions"]
        if task:
            body["parameters"]["instruct"] = task
    else:
        body["input"] = (
            [x["text"] for x in inputs]
            if protocol == "openai"
            else [{"image": x["image"].split(",", 1)[1]} if "image" in x else x for x in inputs]
        )
        body["encoding_format" if protocol == "openai" else "embedding_type"] = "float"
        if config["send_dimensions"]:
            body["dimensions"] = config["dimensions"]
        if protocol == "jina" and task:
            body["task"] = task
    try:
        async with await client_for({"endpoint": config["endpoint"], "config": config}) as client:
            response = await client.post(
                config["endpoint"], json=body, headers={"Authorization": "Bearer " + secret}
            )
            if response.status_code in (401, 403):
                raise Problem("embedding_auth_failed", "模型服务拒绝认证，请检查 API Key 与模型权限", 502)
            if response.status_code == 429:
                raise Problem("embedding_rate_limited", "模型服务达到配额或限流，请稍后手动重试", 503)
            if response.status_code != 200:
                raise Problem(
                    "embedding_provider_error", "模型服务拒绝请求，请核对协议、模型、维度与输入能力", 502
                )
            data = response.json()
        rows = data["output"]["embeddings"] if protocol == "dashscope" else data["data"]
        if (
            not isinstance(rows, list)
            or len(rows) != len(items)
            or any(not isinstance(row, dict) or type(row.get("index")) is not int for row in rows)
            or sorted(row["index"] for row in rows) != list(range(len(items)))
        ):
            raise ValueError("invalid_indices")
        vectors = validate_vectors(
            [{"dense": row["embedding"]} for row in sorted(rows, key=lambda x: x["index"])],
            len(items),
            config["dimensions"],
        )
        return {"vectors": vectors, "usage": usage_fields(data.get("usage", {}))}
    except Problem:
        raise
    except httpx.HTTPError, TimeoutError, OSError:
        raise Problem("embedding_unavailable", "模型服务暂不可用，未自动重复发送内容", 503) from None
    except KeyError, TypeError, ValueError:
        raise Problem("embedding_invalid_response", "模型服务返回格式无效", 502) from None


def embed(descriptor, items, purpose="document", *, owner_id=None, reference=None):
    if descriptor["profile_id"] is None:
        if any(x.get("image") for x in items):
            raise Problem("embedding_images_unsupported", "本地模型只接收文本", 422)
        response = httpx.post(
            settings().model_url + "/embed",
            json={
                "texts": [x["text"] for x in items],
                "priority": "query" if purpose == "query" else "import",
            },
            timeout=180 if purpose == "document" else 40,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("revision") != descriptor["revision"]:
            raise Problem("model_mismatch", "模型版本与当前索引不一致", 503)
        rows = [
            {
                "dense": x["dense"],
                "sparse": {"indices": [int(k) for k in x["sparse"]], "values": list(x["sparse"].values())},
            }
            for x in data["items"]
        ]
        return {
            "vectors": validate_vectors(rows, len(items), descriptor["dimensions"], sparse=True),
            "usage": {},
        }
    from .embedding_config import runtime_profile

    config, secret = runtime_profile(descriptor)
    if owner_id is None:
        raise Problem("metering_owner_required", "云端检索请求缺少计量账户", 503)
    from .metering import cloud_call
    return asyncio.run(cloud_call(owner_id, config, secret, items, purpose, reference=reference))
