"""Explicit, billed synthetic probes. Never execute business or external tools."""

import asyncio
import base64
import json
import time
from io import BytesIO

from PIL import Image, ImageDraw
from sqlalchemy import select

from . import assistant_config as catalog
from . import assistant_providers as providers
from . import assistant_runtime as runtime
from .common import Problem
from .db import transaction
from .models import AssistantRun, AssistantUsage, now, uid

LABELS = {"text": "文字与 SSE", "tools": "工具往返", "images": "图片识别", "reasoning": "思考摘要", "structured": "JSON 输出"}
TOOL = {"name": "kc_capability_echo", "description": "Synthetic echo, no side effects.",
    "schema": {"type": "object", "properties": {"value": {"type": "string", "enum": ["ping"]}},
        "required": ["value"], "additionalProperties": False}}
PROMPTS = {
    "text": "KC_CAP_TEXT: Reply with exactly KC_OK.",
    "tools": "KC_CAP_TOOLS: Call kc_capability_echo once with value ping. Then reply with the exact tool result, without calling again.",
    "images": 'KC_CAP_IMAGE: Identify the colors of the left and right halves. Reply only JSON {"left":"color","right":"color"} using lowercase English colors.',
    "reasoning": "KC_CAP_REASONING: Solve 17 * 19. Briefly verify your result, then answer 323.",
    "structured": 'KC_CAP_JSON: Reply only with the JSON object {"ok":true,"count":2}. No markdown.',
}


def sample_image():
    picture = Image.new("RGB", (128, 64), "red")
    ImageDraw.Draw(picture).rectangle((64, 0, 127, 63), fill="blue")
    output = BytesIO()
    picture.save(output, format="PNG")
    return {"mime": "image/png", "width": 128, "height": 64, "data": base64.b64encode(output.getvalue()).decode()}


def report(run_id, name, value):
    with transaction() as db:
        run = runtime.checked_run(db, run_id)
        run.capability_report = {"connection_version": run.connection_version,
            "checks": {**run.capability_report.get("checks", {}), name: value}, "updated_at": now().isoformat()}
        runtime.emit(db, run, "capability", run.capability_report)


def new_usage(run_id, connection):
    with transaction() as db:
        run = runtime.checked_run(db, run_id)
        run.round_count += 1
        if run.round_count > 6:
            raise Problem("capability_limit", "能力测试已达到调用上限", 409)
        row = AssistantUsage(id=uid(), run_id=run.id, owner_id=run.owner_id,
            connection_id=connection["id"], model=connection["config"]["model"],
            protocol=connection["protocol"], round=run.round_count, purpose="capability")
        db.add(row)
        return row.id


def observed_event(run_id):
    with transaction() as db:
        current = runtime.checked_run(db, run_id)
        current.first_event_at = current.first_event_at or now()
        current.heartbeat_at = now()


async def call(run_id, connection, history, tools, effort):
    from .metering import reserve_assistant
    # Revalidate the exact saved configuration before every external request.
    run = await asyncio.to_thread(runtime.snapshot, run_id)
    await asyncio.to_thread(catalog.get_connection, run.connection_id, version=run.connection_version, allow_disabled=True)
    usage_id = await asyncio.to_thread(new_usage, run_id, connection)
    await asyncio.to_thread(reserve_assistant, run_id, usage_id, connection, history, tools, effort, purpose="capability")
    accumulator = providers.ResponseAccumulator(connection["protocol"], connection["id"], model=connection["config"]["model"])
    complete, events, last_heartbeat = False, 0, 0.0
    try:
        async for kind, payload in providers.stream_model(connection, history, tools, effort, accumulator):
            # Only retain streaming timing/counts, not response bodies or opaque reasoning.
            current = time.monotonic()
            if events == 0 or current - last_heartbeat >= 1.0:
                await asyncio.to_thread(observed_event, run_id)
                last_heartbeat = current
            events += 1
        message = accumulator.message()
        complete = True
    finally:
        await asyncio.shield(asyncio.to_thread(runtime.save_usage, usage_id, accumulator, complete))
    usage = providers.normalize_usage(connection["protocol"], accumulator.raw_usage)
    return message, accumulator, {"usage_id": usage_id, "stream_events": events,
        "usage_complete": usage.get("input_tokens") is not None and usage.get("output_tokens") is not None,
        "missing_usage_fields": [key for key in runtime.METRICS if usage.get(key) is None]}


def matches_json(text, expected):
    try:
        return json.loads(text.strip()) == expected
    except (ValueError, TypeError):
        return False


async def execute_tests(run_id):
    run = await asyncio.to_thread(runtime.snapshot, run_id)
    connection = await asyncio.to_thread(catalog.get_connection, run.connection_id, version=run.connection_version, allow_disabled=True)
    connection["private_system"] = "You are running an administrator's synthetic capability test. Follow the test exactly. Never request any other tools."
    for name in run.model["capability_checks"]:
        if name == "images" and not connection["config"].get("supports_images"):
            await asyncio.to_thread(report, run_id, name, {"state": "skipped", "reason": "image_disabled"})
            continue
        if name == "reasoning" and run.reasoning in {"default", "none"}:
            await asyncio.to_thread(report, run_id, name, {"state": "skipped", "reason": "reasoning_not_requested"})
            continue
        await asyncio.to_thread(report, run_id, name, {"state": "running"})
        tools = [TOOL] if name == "tools" else []
        history = [{"role": "user", "content": PROMPTS[name]}]
        if name == "images":
            history[0]["images"] = [sample_image()]
        # Configured output ceiling and reasoning parameters are actually tested.
        try:
            message, accumulator, metrics = await call(run_id, connection, history, tools, run.reasoning)
            calls = [metrics]
            passed = False
            reason = "unexpected_response"
            if name == "tools":
                proposed = message["tool_calls"]
                if len(proposed) == 1 and proposed[0]["name"] == TOOL["name"] and matches_json(proposed[0]["arguments"], {"value": "ping"}):
                    # A local constant is the entire fake tool; never route through invoke/MCP.
                    history += [message, {"role": "tool", "tool_call_id": proposed[0]["id"], "content": "KC_TOOL_OK"}]
                    answer, _, followup = await call(run_id, connection, history, tools, run.reasoning)
                    calls.append(followup)
                    passed = answer["content"].strip() == "KC_TOOL_OK" and not answer["tool_calls"]
            elif not message["tool_calls"]:
                if name == "text":
                    passed = message["content"].strip() == "KC_OK" and metrics["stream_events"] > 0
                elif name == "images":
                    passed = matches_json(message["content"], {"left": "red", "right": "blue"})
                elif name == "structured":
                    passed = matches_json(message["content"], {"ok": True, "count": 2})
                else:
                    passed = bool(accumulator.reasoning.strip())
                    reason = "summary_not_exposed"
            state = "passed" if passed else "unverified" if name == "reasoning" else "failed"
            await asyncio.to_thread(report, run_id, name, {"state": state, "reason": "verified" if passed else reason, "calls": calls})
        except Problem as error:
            await asyncio.to_thread(report, run_id, name, {"state": "failed", "reason": error.code})
            # Unknown outcome, changed settings, quota/auth/session problems stop the suite.
            raise


def latest(actor, connection_id):
    catalog.admin_only(actor)
    connection = catalog.get_connection(connection_id, allow_disabled=True, actor=actor, manage=True)
    if connection["kind"] != "model":
        raise Problem("invalid_model", "请选择模型连接", 422)
    with transaction() as db:
        active = db.scalar(select(AssistantRun).where(AssistantRun.connection_id == connection_id,
            AssistantRun.owner_id == actor.user_id, AssistantRun.state.in_(runtime.ACTIVE),
            AssistantRun.capability_report != {}).limit(1))
        rows = list(db.scalars(select(AssistantRun).where(AssistantRun.connection_id == connection_id,
            AssistantRun.capability_report != {}).order_by(AssistantRun.created_at.desc()).limit(5)))
        return {"version": connection["version"], "active_run": {"id": active.id, "state": active.state} if active else None,
            "items": [{"id": row.id,
            "state": row.state, "created_at": row.created_at, "finished_at": row.finished_at,
            "connection_version": row.connection_version, "current": row.connection_version == connection["version"],
            "report": row.capability_report} for row in rows]}
