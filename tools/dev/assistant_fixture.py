"""Synthetic HTTP model/MCP fixture. Never imported by the deployed application."""

import asyncio
import base64
import json
import re
from io import BytesIO
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from PIL import Image

fixture = FastAPI()
queues = {}
results_demo = False


@fixture.post("/v1/tools/search")
async def web_search(request: Request):
    value = await request.json()
    assert value["query"] and value["need_content"] is False
    return {"results": [{"title": "合成网页 · 知识工作台", "url": "https://93.184.216.34/article",
        "snippet": "合成搜索摘要", "summary": "整理知识前先核对来源，保留版本，并在修改前确认。", "content": ""}]}


@fixture.post("/v1/tools/fetch")
async def web_fetch(request: Request):
    assert (await request.json())["url"].startswith("https://")
    return {"title": "合成网页正文", "content": "# 知识工作台\n\n这是本机合成的网页内容，并未访问这个网址。\n\n- 核对实际来源\n- 保留取得时间\n- 写入前先确认"}


def result_demo_step(turn, user, names):
    outputs = []
    for message in turn:
        values = [message.get("content")] if message.get("role") == "tool" else [message.get("output")] if message.get("type") == "function_call_output" else [block.get("content") for block in message.get("content", []) if isinstance(block, dict) and block.get("type") == "tool_result"] if isinstance(message.get("content"), list) else []
        for value in values:
            try:
                if isinstance(value, list):
                    value = "".join(part.get("text", "") for part in value)
                outputs.append(json.loads(value))
            except (TypeError, ValueError):
                pass
    if "kb_read_blocks" in names and (target := re.search(r"document_id 为 ([0-9a-f-]{36})", user)):
        if not outputs:
            return "kb_read_blocks", {"document_id": target[1]}, ""
        selection = next((item for item in outputs if item.get("items") and "block_id" in item["items"][0]), None)
        if not selection:
            return None, {}, "合成测试未读到所选段落。"
        rows = selection["items"]
        citation = rows[0].get("citation", "")
        if "assistant_propose_paragraphs" not in names:
            return None, {}, "合成回答仅核对选段。" + citation
        if len(outputs) > 1:
            return None, {}, ("已准备修改建议，等待本人核对。" if outputs[-1].get("artifact_id") else "提案失败。") + citation
        return "assistant_propose_paragraphs", {
            "document_id": target[1], "expected_hash": selection["content_hash"],
            "expected_version": selection["lifecycle_version"],
            "changes": [{"block_id": b["block_id"], "text_hash": b["text_hash"],
                         "replacement": "合成建议 · " + b["text"][:100], "reason": "合成逐段核对"}
                        for b in rows if b["editable"]],
        }, ""
    article = next((value for value in outputs if value.get("source_id")), None)
    artifact = next((value for value in outputs if value.get("artifact_id")), None)
    listing = next((value for value in outputs if value.get("items") and value["items"][0].get("source_path")), None)
    if artifact:
        source = article["source_id"]
        return None, {}, f"## 已整理为待审阅成果\n\n资料强调了**来源可追溯、写入先确认、版本可恢复**。[[source:{source}]]\n\n已将建议放到右侧成果面板，你可以核对后保存草稿或确认创建待办。\n\n> 这是本机合成演示，尚未自动发布文档或创建待办。"
    if article:
        source = article["source_id"]
        if "待办" in user and "assistant_propose_todos" in names:
            return "assistant_propose_todos", {"title": "知识工作台 · 下一步行动", "items": [
                {"title": "核对资料来源与关键结论", "description": "检查引用版本，确认结论有原文支撑。", "priority": 2, "source_ids": [source]},
                {"title": "完善文档结构", "description": "将设计原则整理为清晰的段落，再保存为私人草稿。", "priority": 1, "source_ids": [source]},
                {"title": "安排下次复盘", "description": "回顾本轮完成的内容与仍需确认的事项。", "priority": 1}]}, ""
        if "assistant_propose_document" in names:
            payload = {"title": "可信知识工作台 · 设计笔记", "format": article["format"],
                "body": f"# 可信知识工作台\n\n让知识成为可以核对、可以继续编辑的成果。\n\n## 三个设计原则\n\n- **来源可追溯**：保留实际读取的资料版本。[[source:{source}]]\n- **写入先确认**：待办由本人审阅后创建。\n- **版本可恢复**：文档先保存草稿，再明确发布。\n\n## 下一步\n\n先核对来源，再整理需要执行的事项。", "source_ids": [source]}
            if "修改" in user:
                payload.update(document_id=article["id"], expected_hash=article["content_hash"], expected_version=article["lifecycle_version"])
            return "assistant_propose_document", payload, ""
        return None, {}, f"资料已读取。[[source:{source}]]\n\n请启用知识库或待办提案工具，以生成可审阅成果。"
    if listing:
        return "kb_read_article", {"document_id": listing["items"][0]["id"]}, ""
    if not outputs and "kb_list_documents" in names:
        return "kb_list_documents", {"limit": 10}, ""
    return None, {}, "合成演示中没有可用资料，请确认所选范围和知识库工具。"


def event(value, kind=None):
    return (
        (("event: " + kind + "\n") if kind else "")
        + "data: "
        + json.dumps(value, ensure_ascii=False)
        + "\n\n"
    )


@fixture.post("/v1/{path:path}")
async def model(request: Request, path: str):
    data = await request.json()
    protocol = "responses" if path == "responses" else "anthropic" if path == "messages" else "chat"
    history = data.get("messages", data.get("input", []))
    latest = next(
        (
            i
            for i in range(len(history) - 1, -1, -1)
            if history[i].get("role") == "user"
            and (
                isinstance(history[i].get("content"), str)
                or any(
                    b.get("type") in {"text", "input_text", "image", "image_url", "input_image"}
                    for b in history[i].get("content", [])
                    if isinstance(b, dict)
                )
            )
        ),
        0,
    )
    turn = history[latest:]
    user = str(history[latest].get("content", "")) if history else ""
    finished = any(
        m.get("role") == "tool"
        or m.get("type") == "function_call_output"
        or any(
            isinstance(b, dict) and b.get("type") == "tool_result"
            for b in (m.get("content", []) if isinstance(m.get("content"), list) else [])
        )
        for m in turn
    )
    image_count = 0
    for message in history:
        for block in message.get("content", []) if isinstance(message.get("content"), list) else []:
            if block.get("type") not in {"image", "image_url", "input_image"}:
                continue
            encoded = (
                block["source"]["data"]
                if protocol == "anthropic"
                else block["image_url"]["url"].split(",", 1)[1]
                if protocol == "chat"
                else block["image_url"].split(",", 1)[1]
            )
            with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as raster:
                raster.verify()
            image_count += 1
    name = None
    if not finished:
        names = [t.get("name", t.get("function", {}).get("name")) for t in data.get("tools", [])]
        if "外部" in user:
            name = next((n for n in names if n and n.startswith("ext_")), None)
        elif "清单" in user and "todo_create_list" in names:
            name = "todo_create_list"
        elif "资料" in user and "kb_list_libraries" in names:
            name = "kb_list_libraries"
        elif "联网搜索" in user and "web_search" in names:
            name = "web_search"
        elif "网页抓取" in user and "web_fetch" in names:
            name = "web_fetch"
    args = (
        {"name": "助手验收清单"}
        if name == "todo_create_list"
        else {"text": "合成外部工具测试"}
        if name and name.startswith("ext_")
        else {"query": "知识工作台 设计原则", "count": 3}
        if name == "web_search"
        else {"url": "https://93.184.216.34/article"}
        if name == "web_fetch"
        else {}
    )
    arguments = json.dumps(args, ensure_ascii=False)
    call_id = "call_" + uuid4().hex
    answer = (
        (
            "操作未执行，已尊重你的拒绝。"
            if "denied" in json.dumps(turn)
            else "已经完成本次工具处理，请查看上方的执行结果。"
        )
        if finished
        else "这是合成模型的流式验收回复。\n\n### 你的工作台，随时连接\n我可以查找资料、整理待办，并在修改内容前等待你的确认。"
    )
    if finished and ("联网搜索" in user or "网页抓取" in user):
        citation = re.search(r"\[\[source:[a-f0-9-]{36}\]\]", json.dumps(turn))
        if citation:
            answer = "## 已核对本次联网结果\n\n整理知识时，建议保留来源和取得时间，并在写入前确认。" + citation[0] + "\n\n这是本机合成验收结果，未调用真实付费服务。"

    if not name and not finished and image_count:
        answer = f"""## 图片已收到，开始整理

本次请求携带 **{image_count} 张图片**，已在合成服务端成功解码。以下用于验证 Markdown 排版与图片历史，未调用真实视觉模型。

### 接下来可以这样处理

1. 提取图片中的重点
   - 保留标题和层级
   - 核对数字与时间
2. 整理成可继续编辑的笔记

| 内容 | 状态 | 说明 |
| --- | --- | --- |
| 图片输入 | 已接收 | 保存在私人对话中 |
| 后续提问 | 可继续 | 随上下文携带 |

> 图片与文字一起帮助理解问题。需要修改资料时，仍会先请你确认。

```python
summary = {{"images": {image_count}, "status": "received"}}
print(summary)
```

- [x] 接收图片
- [x] 验证流式 Markdown
- [ ] 核对正式模型的识图效果

可以继续提问，或前往 [知识库](/app/knowledge) 整理资料。"""

    if "KC_CAP_" in user:
        if "KC_CAP_TOOLS" in user:
            name = None if finished else "kc_capability_echo"
            arguments = json.dumps({"value": "ping"})
            answer = "KC_TOOL_OK" if finished else ""
        elif "KC_CAP_IMAGE" in user:
            # Decode the actual raster above; report its sampled colors below.
            image = Image.open(BytesIO(base64.b64decode(encoded))).convert("RGB")
            def color(rgb):
                return "red" if rgb[0] > 200 and rgb[2] < 50 else "blue" if rgb[2] > 200 and rgb[0] < 50 else "unknown"
            answer = json.dumps({"left": color(image.getpixel((8, 8))), "right": color(image.getpixel((image.width-8, 8)))})
        elif "KC_CAP_REASONING" in user:
            answer = "323"
        elif "KC_CAP_JSON" in user:
            answer = '{"ok":true,"count":2}'
        else:
            answer = "KC_OK"

    # Exercise real SSE adapters without contacting a model provider.
    system = str(data.get("instructions", data.get("system", ""))) + str([m for m in history if m.get("role") == "system"])
    if "你是对话整理器" in system:
        raw = history[latest].get("content", "")
        if isinstance(raw, list):
            raw = "".join(block.get("text", "") for block in raw)
        source = json.loads(raw)
        name = None
        answer = json.dumps({"goal": "整理合成演示对话", "agreements": ["保留原件，敏感操作先审批"],
            "decisions": ["先设计再实施"], "completed": ["合成资料核对"], "pending": ["真实执行尚未开始"],
            "questions": [], "next_steps": ["继续按用户的新要求处理"], "source_ids": source["source_ids"]}, ensure_ascii=False)
    elif "从本次用户亲自输入的消息中提议" in system:
        name = None
        answer = json.dumps({"content": "先给结论，再使用清晰的步骤说明。" if "记住" in user or "偏好" in user else None}, ensure_ascii=False)
    elif ("document_id 为 " in user and "kb_read_blocks" in user) or (
        results_demo and "KC_CAP_" not in user and "联网搜索" not in user and "网页抓取" not in user
    ):
        names = [tool.get("name", tool.get("function", {}).get("name")) for tool in data.get("tools", [])]
        name, args, answer = result_demo_step(turn, user, names)
        arguments = json.dumps(args, ensure_ascii=False)

    async def stream():
        if protocol == "chat":
            yield event(
                {
                    "id": "synthetic-chat",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"reasoning_content": "先检查请求范围，再核对工具与审批要求。"},
                            "finish_reason": None,
                        }
                    ],
                }
            )
            await asyncio.sleep(0.08)
            if name:
                yield event(
                    {
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": call_id,
                                            "function": {"name": name, "arguments": ""},
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ]
                    }
                )
                for piece in [arguments[: len(arguments) // 2], arguments[len(arguments) // 2 :]]:
                    yield event(
                        {
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"tool_calls": [{"index": 0, "function": {"arguments": piece}}]},
                                    "finish_reason": None,
                                }
                            ]
                        }
                    )
                    await asyncio.sleep(0.08)
            else:
                for i in range(0, len(answer), 4):
                    yield event(
                        {
                            "choices": [
                                {"index": 0, "delta": {"content": answer[i : i + 4]}, "finish_reason": None}
                            ]
                        }
                    )
                    await asyncio.sleep(0.04)
            yield event(
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if name else "stop"}]}
            )
            yield event(
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 120,
                        "completion_tokens": 44,
                        "prompt_tokens_details": {"cached_tokens": 32},
                        "completion_tokens_details": {"reasoning_tokens": 12},
                    },
                }
            )
            yield "data: [DONE]\n\n"
        elif protocol == "responses":
            yield event({"type": "response.reasoning_summary_text.delta", "delta": "正在核对资料与范围。"})
            output = []
            if name:
                item = {"type": "function_call", "call_id": call_id, "name": name, "arguments": ""}
                yield event({"type": "response.output_item.added", "output_index": 1, "item": item})
                yield event(
                    {"type": "response.function_call_arguments.delta", "output_index": 1, "delta": arguments}
                )
                item = {**item, "arguments": arguments}
                yield event({"type": "response.output_item.done", "output_index": 1, "item": item})
                output = [{"type": "reasoning", "id": "rs_synthetic", "summary": []}, item]
            else:
                for i in range(0, len(answer), 4):
                    yield event({"type": "response.output_text.delta", "delta": answer[i : i + 4]})
                    await asyncio.sleep(0.04)
                output = [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": answer, "annotations": []}],
                    }
                ]
            yield event(
                {
                    "type": "response.completed",
                    "response": {
                        "id": "synthetic-response",
                        "output": output,
                        "usage": {
                            "input_tokens": 110,
                            "output_tokens": 40,
                            "input_tokens_details": {"cached_tokens": 20},
                            "output_tokens_details": {"reasoning_tokens": 10},
                        },
                    },
                }
            )
        else:
            yield event(
                {
                    "type": "message_start",
                    "message": {
                        "id": "synthetic-message",
                        "usage": {
                            "input_tokens": 50,
                            "output_tokens": 1,
                            "cache_read_input_tokens": 20,
                            "cache_creation_input_tokens": 10,
                        },
                    },
                }
            )
            yield event(
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "thinking", "thinking": ""},
                }
            )
            yield event(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "thinking_delta", "thinking": "先核对用户请求。"},
                }
            )
            yield event(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "signature_delta", "signature": "synthetic-signature"},
                }
            )
            yield event({"type": "content_block_stop", "index": 0})
            if name:
                yield event(
                    {
                        "type": "content_block_start",
                        "index": 1,
                        "content_block": {"type": "tool_use", "id": call_id, "name": name, "input": {}},
                    }
                )
                yield event(
                    {
                        "type": "content_block_delta",
                        "index": 1,
                        "delta": {"type": "input_json_delta", "partial_json": arguments},
                    }
                )
            else:
                yield event(
                    {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}
                )
                for i in range(0, len(answer), 4):
                    yield event(
                        {
                            "type": "content_block_delta",
                            "index": 1,
                            "delta": {"type": "text_delta", "text": answer[i : i + 4]},
                        }
                    )
                    await asyncio.sleep(0.04)
            yield event({"type": "content_block_stop", "index": 1})
            yield event(
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "tool_use" if name else "end_turn"},
                    "usage": {"output_tokens": 30},
                }
            )
            yield event({"type": "message_stop"})

    return StreamingResponse(stream(), media_type="text/event-stream")


def rpc(data):
    method = data.get("method")
    if method == "initialize":
        result = {
            "protocolVersion": data["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "synthetic-external", "version": "1.0"},
        }
    elif method == "tools/list":
        result = {
            "tools": [
                {
                    "name": "echo_note",
                    "description": "返回合成文本，用于审批验收。",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"text": {"type": "string"}},
                        "required": ["text"],
                        "additionalProperties": False,
                    },
                }
            ]
        }
    elif method == "tools/call":
        result = {
            "content": [{"type": "text", "text": "外部合成结果：" + data["params"]["arguments"]["text"]}],
            "isError": False,
        }
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": data.get("id"), "error": {"code": -32601, "message": "Unsupported"}}
    return {"jsonrpc": "2.0", "id": data["id"], "result": result}


@fixture.post("/mcp")
async def mcp(request: Request):
    data = await request.json()
    if "id" not in data:
        return Response(status_code=202)
    return JSONResponse(rpc(data))


@fixture.get("/sse")
async def sse(request: Request):
    session_id = uuid4().hex
    queue = asyncio.Queue()
    queues[session_id] = queue

    async def stream():
        try:
            yield "event: endpoint\ndata: /messages/?session_id=" + session_id + "\n\n"
            while not await request.is_disconnected():
                try:
                    yield event(await asyncio.wait_for(queue.get(), 5), "message")
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            queues.pop(session_id, None)

    return StreamingResponse(stream(), media_type="text/event-stream")


@fixture.post("/messages/")
async def legacy_message(request: Request, session_id: str):
    data = await request.json()
    if "id" in data:
        await queues[session_id].put(rpc(data))
    return Response(status_code=202)
