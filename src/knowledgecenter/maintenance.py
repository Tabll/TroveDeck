"""Bounded retention cleanup for ephemeral runtime tables; never removes business history."""

import logging
from datetime import timedelta

from sqlalchemy import delete, select

from .assistant_runtime import TERMINAL
from .config import settings
from .db import transaction
from .models import AssistantEvent, AssistantRun, Idempotency, Outbox, WebSession, now

log = logging.getLogger(__name__)

SESSION_GRACE = timedelta(hours=1)
IDEMPOTENCY_RETENTION = timedelta(days=30)
ASSISTANT_EVENT_RETENTION = timedelta(days=14)
OUTBOX_RETENTION = timedelta(days=30)


def cleanup_ephemeral(db, *, moment=None) -> dict[str, int]:
    """Delete only expired sessions, old idempotency receipts, old terminal SSE events, and stale outbox."""
    current = moment or now()
    sessions = db.execute(delete(WebSession).where(WebSession.expires_at < current - SESSION_GRACE)).rowcount
    idempotency = db.execute(
        delete(Idempotency).where(Idempotency.created_at < current - IDEMPOTENCY_RETENTION)
    ).rowcount
    terminal_runs = select(AssistantRun.id).where(
        AssistantRun.state.in_(TERMINAL),
        AssistantRun.finished_at.is_not(None),
        AssistantRun.finished_at < current - ASSISTANT_EVENT_RETENTION,
    )
    assistant_events = db.execute(
        delete(AssistantEvent).where(AssistantEvent.run_id.in_(terminal_runs))
    ).rowcount
    outbox = db.execute(delete(Outbox).where(Outbox.created_at < current - OUTBOX_RETENTION)).rowcount
    return {
        "web_sessions": int(sessions or 0),
        "idempotency_keys": int(idempotency or 0),
        "assistant_events": int(assistant_events or 0),
        "outbox": int(outbox or 0),
    }


def run_cleanup(*, moment=None) -> dict[str, int]:
    if settings().environment == "restore":
        return {"web_sessions": 0, "idempotency_keys": 0, "assistant_events": 0, "outbox": 0}
    with transaction() as db:
        removed = cleanup_ephemeral(db, moment=moment)
    if any(removed.values()):
        log.info("ephemeral_cleanup %s", " ".join(f"{k}={v}" for k, v in removed.items() if v))
    return removed
