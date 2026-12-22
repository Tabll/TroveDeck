"""Separate synthetic ASR preview; no real microphone/provider required for QA."""

import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.dev import assistant_preview as preview  # noqa: E402

preview.COMPOSER = True
preview.PORT = 18064
preview.DATABASE = "kc_asr_preview_20261115"
preview.ROOT = ".local/speech-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}", KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source", KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
)


def initialize():
    import asyncio

    from fastapi import Request
    from sqlalchemy import select

    from knowledgecenter import assistant_config as catalog
    from knowledgecenter import assistant_speech, membership
    from knowledgecenter.common import Actor
    from knowledgecenter.db import transaction
    from knowledgecenter.models import AssistantConnection, MembershipPlan, User

    app = preview.initialize()
    with transaction() as db:
        owner = db.scalar(select(User).where(User.username == "assistant-preview"))
        actor = Actor(owner.id, "user:" + owner.id, admin=True)
        membership.defaults(db)
        free = db.get(MembershipPlan, membership.FREE_ID)
        free.limits = {**free.limits, "asr_seconds_limit": 600}
        for user in db.scalars(select(User)):
            user.legacy_access = False
    with transaction(vault=True) as db:
        exists = db.scalar(select(AssistantConnection.id).where(AssistantConnection.kind == "speech"))
    if not exists:
        catalog.save_connection(actor, catalog.ConnectionInput(kind="speech", protocol="deepseek_asr",
            name="Synthetic · 语音识别", endpoint=f"http://127.0.0.1:{preview.PORT}/synthetic",
            api_key="synthetic-asr-key", allow_private=True, enabled=True), key=str(uuid4()))

    @app.post("/synthetic/v1/tools/asr")
    async def synthetic_asr(request: Request):
        assert request.headers.get("authorization") == "Bearer synthetic-asr-key"
        raw = await request.body()
        audio = raw.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
        duration = assistant_speech.validate_audio(audio)
        await asyncio.sleep(2)
        return {"request_id": "synthetic-" + str(uuid4()), "text": "这是一段合成语音识别结果，用于检查试听、文字编辑和插入输入框的流程。未调用真实供应商。", "duration_ms": duration}

    # The inherited chat fixture mounts a catch-all /synthetic router.
    app.router.routes.insert(0, app.router.routes.pop())
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=preview.PORT, access_log=False)
