"""Owned calendar schedules and transactional internal automations (no external payments)."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator
from sqlalchemy import case, func, or_, select

from . import error_reporting, ledger, payroll, todos
from .actions import Empty, Input, action
from .common import Actor, Problem, audit, expected, fields
from .config import settings
from .db import transaction
from .models import (
    Book,
    CalendarSchedule,
    LedgerTransaction,
    Salary,
    ScheduleRun,
    Todo,
    now,
)
from .recurrence import next_occurrence, occurrences


def zone(value):
    try:
        return ZoneInfo(value)
    except ZoneInfoNotFoundError, ValueError:
        raise ValueError("请输入有效的 IANA 时区") from None


class EntryConfig(Input):
    book_id: str
    account_id: str
    currency: str = "CNY"
    kind: Literal["expense", "income", "transfer"] = "expense"
    amount: str = "0"
    counter_account_id: str | None = None
    category: str = Field(default="定时记账", min_length=1, max_length=120)


class Definition(Input):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    location: str = Field(default="", max_length=200)
    color: Literal["sage", "blue", "amber", "rose"] = "sage"
    start_at: datetime
    timezone: str = Field(default="Asia/Shanghai", max_length=64)
    all_day: bool = False
    duration_minutes: int = Field(default=60, ge=1, le=10080)
    repeat: Literal["none", "daily", "weekly", "monthly"] = "none"
    interval: int = Field(default=1, ge=1, le=120)
    until_date: date | None = None
    missed_policy: Literal["catch_up", "latest"] = "catch_up"
    action_kind: Literal["event", "todo", "entry", "salary"] = "event"
    list_id: str | None = None
    entry: EntryConfig | None = None
    salary: payroll.SalaryConfig | None = None
    salary_advance_days: int = Field(default=7, ge=0, le=28)
    salary_period_offset: Literal[-1, 0] = -1

    @model_validator(mode="after")
    def validate_definition(self):
        zone(self.timezone)
        if self.start_at.tzinfo or not 2000 <= self.start_at.year <= 2200:
            raise ValueError("开始时间需为 2000–2200 年的本地时间，不含偏移量")
        if self.start_at.microsecond:
            raise ValueError("时间精度为秒")
        if self.until_date and (self.until_date < self.start_at.date() or self.until_date.year > 2200):
            raise ValueError("结束日期必须不早于开始日期，且不超过 2200 年")
        if self.all_day and self.action_kind != "event":
            raise ValueError("自动操作需要具体执行时间")
        if self.all_day:
            self.start_at = self.start_at.replace(hour=0, minute=0, second=0)
            self.duration_minutes = 1440
        if (self.action_kind == "todo") != bool(self.list_id):
            raise ValueError("自动待办必须指定清单")
        if (self.action_kind == "entry") != bool(self.entry):
            raise ValueError("自动记账必须指定账户配置")
        if (self.action_kind == "salary") != bool(self.salary):
            raise ValueError("工资计划必须指定工资配置")
        if self.salary:
            if self.repeat != "monthly" or self.interval != 1:
                raise ValueError("工资计划按每月预填")
            if self.salary.net_override is not None:
                raise ValueError("实发金额仅在本期工资核对时调整，不固定在周期计划中")
        return self


class SaveSchedule(Input):
    schedule_id: str | None = None
    expected_version: int | None = None
    definition: Definition


class ScheduleID(Input):
    schedule_id: str


class ScheduleState(ScheduleID):
    expected_version: int = Field(ge=1)
    state: Literal["active", "paused", "archived"]


class RunChange(Input):
    run_id: str
    expected_version: int = Field(ge=1)
    operation: Literal["retry", "skip"]


class CalendarRange(Input):
    start_date: date
    end_date: date
    timezone: str = "Asia/Shanghai"
    sources: list[Literal["event", "todo", "finance", "salary"]] = Field(
        default_factory=lambda: ["event", "todo", "finance", "salary"], max_length=4
    )
    include_completed: bool = True

    @model_validator(mode="after")
    def validate_range(self):
        zone(self.timezone)
        if not 0 < (self.end_date - self.start_date).days <= 93:
            raise ValueError("日历范围为 1–93 天，结束日期不含当天")
        return self


def validate_resources(db, actor, definition):
    if definition.list_id:
        item = todos.get_list(db, actor, definition.list_id, "todo:write")
        if item.archived:
            raise Problem("archived_list", "待办清单已归档")
    if definition.entry:
        e = definition.entry
        ledger.get_book(db, actor, e.book_id, "finance:write")
        account = ledger.get_account(db, e.book_id, e.account_id)
        if account.currency != e.currency:
            raise Problem("currency_mismatch", "资金账户币种不匹配")
        target_id = e.counter_account_id
        ledger.money(e.amount, e.currency)
        if e.kind == "transfer" and not target_id:
            raise Problem("target_required", "请选择转入账户")
        if e.kind != "transfer" and target_id:
            raise Problem("unexpected_target", "只有转账使用转入账户")
        if target_id:
            target = ledger.get_account(db, e.book_id, target_id)
            if target.id == account.id or target.currency != e.currency:
                raise Problem("invalid_target", "转入账户须为同币种的另一账户")
    if definition.salary:
        payroll.validate_resources(db, actor, definition.salary)


def schedule_dict(row):
    result = fields(
        row,
        "id",
        "definition",
        "action_kind",
        "paused",
        "archived_at",
        "next_run_at",
        "version",
        "pause_reason",
        "created_at",
        "updated_at",
    )
    result["next_prefill_at"] = (
        row.next_run_at - timedelta(days=row.definition["salary_advance_days"])
        if row.action_kind == "salary" and row.next_run_at
        else None
    )
    return result


def get_schedule(db, actor, schedule_id, lock=False):
    actor.human()
    query = select(CalendarSchedule).where(
        CalendarSchedule.id == schedule_id, CalendarSchedule.owner_id == actor.user_id
    )
    row = db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise Problem("not_found", "日程不存在", 404)
    return row


@action("calendar_save_schedule", SaveSchedule, "calendar:write", write=True, mcp=False)
def save_schedule(db, actor, data):
    actor.human()
    d = data.definition
    validate_resources(db, actor, d)
    if data.schedule_id:
        row = get_schedule(db, actor, data.schedule_id, lock=True)
        expected(row, data.expected_version)
        if row.archived_at:
            raise Problem("archived_schedule", "已归档日程不能修改", 409)
        if d.action_kind != row.action_kind:
            raise Problem("immutable_action", "已有计划不能更换操作类型，请新建计划")
        last = db.scalar(select(func.max(ScheduleRun.scheduled_at)).where(ScheduleRun.schedule_id == row.id))
        after = max(now(), last) if last else now()
        row.next_run_at = next_occurrence(d, after)
        row.version += 1
    else:
        if (
            db.scalar(
                select(func.count())
                .select_from(CalendarSchedule)
                .where(CalendarSchedule.owner_id == actor.user_id, CalendarSchedule.archived_at.is_(None))
            )
            >= 200
        ):
            raise Problem("schedule_limit", "最多保留 200 个未归档日程，请先归档不再使用的计划")
        first = next_occurrence(d)
        if d.action_kind != "event" and first < now() - timedelta(days=366):
            raise Problem("start_too_old", "自动计划开始时间最多追溯一年，请先核对历史记账")
        row = CalendarSchedule(owner_id=actor.user_id, next_run_at=first)
        db.add(row)
    row.definition, row.action_kind, row.updated_at = d.model_dump(mode="json"), d.action_kind, now()
    db.flush()
    audit(db, actor, "calendar.saved", row.id, version=row.version)
    return schedule_dict(row)


@action("calendar_preview", Definition, "calendar:read", mcp=False)
def preview(db, actor, data):
    actor.human()
    validate_resources(db, actor, data)
    first = next_occurrence(data)
    instants = occurrences(data, first, datetime(9999, 1, 1, tzinfo=UTC), limit=5) if first else []
    return {
        "occurrences": instants,
        "prefill_at": [v - timedelta(days=data.salary_advance_days) for v in instants] if data.salary else [],
        "amounts": payroll.calculate(data.salary) if data.salary else None,
    }


@action("calendar_list_schedules", Empty, "calendar:read", mcp=False)
def list_schedules(db, actor, data):
    actor.human()
    rows = db.scalars(
        select(CalendarSchedule)
        .where(CalendarSchedule.owner_id == actor.user_id, CalendarSchedule.archived_at.is_(None))
        .order_by(CalendarSchedule.created_at.desc())
    ).all()
    return {"items": [schedule_dict(row) for row in rows], "scheduler_enabled": scheduler_enabled()}


@action("calendar_get_schedule", ScheduleID, "calendar:read", mcp=False)
def get_schedule_detail(db, actor, data):
    row = get_schedule(db, actor, data.schedule_id)
    runs = db.scalars(
        select(ScheduleRun)
        .where(ScheduleRun.schedule_id == row.id)
        .order_by(ScheduleRun.scheduled_at.desc())
        .limit(100)
    ).all()
    return {
        **schedule_dict(row),
        "runs": [
            fields(
                r,
                "id",
                "scheduled_at",
                "snapshot",
                "state",
                "result",
                "error",
                "attempts",
                "version",
                "completed_at",
            )
            for r in runs
        ],
    }


@action("calendar_set_state", ScheduleState, "calendar:write", write=True, mcp=False)
def set_state(db, actor, data):
    row = get_schedule(db, actor, data.schedule_id, lock=True)
    expected(row, data.expected_version)
    if row.archived_at:
        raise Problem("archived_schedule", "日程已归档", 409)
    if data.state == "active":
        validate_resources(db, actor, Definition.model_validate(row.definition))
    row.paused, row.pause_reason = data.state != "active", ""
    row.archived_at = now() if data.state == "archived" else None
    row.version += 1
    row.updated_at = now()
    audit(db, actor, "calendar.state", row.id, state=data.state)
    return schedule_dict(row)


def automation_actor(row, definition):
    scopes = {}
    if definition.entry:
        scopes["finance:write"] = [definition.entry.book_id]
    if definition.salary:
        scopes["finance:write"] = [definition.salary.book_id]
    if definition.list_id:
        scopes["todo:write"] = [definition.list_id]
    return Actor(
        row.owner_id, "automation:" + row.id, kind="automation", scopes=scopes, timezone=definition.timezone
    )


def execute_run(db, row, run):
    d = Definition.model_validate(run.snapshot)
    actor = automation_actor(row, d)
    validate_resources(db, actor, d)
    local_day = run.scheduled_at.astimezone(zone(d.timezone)).date()
    result = {"transaction_ids": []}

    def entry(kind, amount, account_id=None, target=None, category=None):
        if not amount:
            return
        tx = ledger.build_entry(
            db,
            actor,
            ledger.Entry(
                book_id=d.entry.book_id,
                account_id=account_id or d.entry.account_id,
                currency=d.entry.currency,
                business_date=local_day,
                occurred_at=run.scheduled_at,
                kind=kind,
                amount=str(amount),
                counter_account_id=target,
                category=category or d.entry.category,
                merchant=d.title,
                note=d.description,
            ),
        )
        db.get(LedgerTransaction, tx["id"]).automation_run_id = run.id
        result["transaction_ids"].append(tx["id"])

    if d.action_kind == "todo":
        item = todos.create_item(
            db,
            actor,
            todos.TodoCreate(
                list_id=d.list_id,
                title=d.title,
                description=d.description,
                due_at=run.scheduled_at,
                timezone=d.timezone,
            ),
        )
        result["todo_id"] = item["id"]
    elif d.action_kind == "entry":
        entry(d.entry.kind, Decimal(d.entry.amount), target=d.entry.counter_account_id)
    elif d.action_kind == "salary":
        period = local_day.replace(day=1)
        if d.salary_period_offset == -1:
            period -= timedelta(days=1)
        salary = payroll.fill_salary(
            db,
            actor,
            payroll.SalaryData(
                title=d.title,
                period=period.strftime("%Y-%m"),
                pay_date=local_day,
                config=d.salary,
            ),
            run_id=run.id,
        )
        result["salary_id"] = salary.id
    run.state, run.result, run.error, run.completed_at = "success", result, "", now()
    audit(db, actor, "calendar.executed", run.id, schedule_id=row.id)


def attempt_run(db, row, run):
    run.attempts += 1
    run.version += 1
    # A savepoint rolls back every posting/todo if any part of the occurrence fails.
    try:
        with db.begin_nested():
            execute_run(db, row, run)
            db.flush()
    except Exception as exc:
        error_reporting.capture(exc, "scheduler", route="execute")
        run.state = "failed"
        run.error = exc.message if isinstance(exc, Problem) else "执行失败，请核对关联资源后重试"
        run.completed_at = now()
        row.paused, row.pause_reason = True, "执行失败，已暂停；请查看执行记录"
        logging.getLogger("knowledgecenter").warning(
            "schedule_failed schedule=%s error_type=%s", row.id, type(exc).__name__
        )


def run_due(at=None, limit=100):
    """One atomic transaction per occurrence; no partially committed or duplicate effects."""
    at = at or now()
    processed = 0
    ready_at = CalendarSchedule.next_run_at - case(
        (
            CalendarSchedule.action_kind == "salary",
            CalendarSchedule.definition["salary_advance_days"].as_integer(),
        ),
        else_=0,
    ) * timedelta(days=1)
    for _ in range(limit):
        with transaction() as db:
            row = db.scalar(
                select(CalendarSchedule)
                .where(
                    CalendarSchedule.action_kind != "event",
                    CalendarSchedule.paused.is_(False),
                    CalendarSchedule.archived_at.is_(None),
                    ready_at <= at,
                )
                .order_by(ready_at, CalendarSchedule.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if row is None:
                break
            d = Definition.model_validate(row.definition)
            instant = row.next_run_at
            upcoming = next_occurrence(d, instant)
            run = db.scalar(
                select(ScheduleRun).where(
                    ScheduleRun.schedule_id == row.id, ScheduleRun.scheduled_at == instant
                )
            )
            if not run:
                run = ScheduleRun(schedule_id=row.id, scheduled_at=instant, snapshot=row.definition)
                db.add(run)
                db.flush()
                if (
                    d.missed_policy == "latest"
                    and upcoming
                    and upcoming - timedelta(days=d.salary_advance_days if d.salary else 0) <= at
                ):
                    run.state, run.completed_at = "skipped", now()
                    run.error = "按计划设置，跳过已被后一期覆盖的错过期次"
                else:
                    attempt_run(db, row, run)
            row.next_run_at = upcoming
            row.version += 1
            row.updated_at = now()
            processed += 1
    return processed


def scheduler_enabled():
    config = settings()
    return (
        config.scheduler_enabled
        and config.component == "service"
        and config.environment in {"development", "production"}
    )


async def scheduler_loop():
    while True:
        try:
            await asyncio.to_thread(run_due)
        except Exception as exc:
            error_reporting.capture(exc, "scheduler", route="tick")
            logging.getLogger("knowledgecenter").error(
                "scheduler_tick_failed error_type=%s", type(exc).__name__
            )
        await asyncio.sleep(30)


@action("calendar_change_run", RunChange, "calendar:write", write=True, mcp=False)
def change_run(db, actor, data):
    actor.human()
    run = db.get(ScheduleRun, data.run_id)
    if not run:
        raise Problem("not_found", "执行记录不存在", 404)
    row = get_schedule(db, actor, run.schedule_id, lock=True)
    db.refresh(run, with_for_update=True)
    expected(run, data.expected_version)
    if run.state != "failed" or row.archived_at:
        raise Problem("invalid_run_state", "只能处理未归档计划的失败记录", 409)
    if data.operation == "retry":
        attempt_run(db, row, run)
    else:
        run.state, run.version = "skipped", run.version + 1
    row.version += 1
    row.updated_at = now()
    audit(db, actor, "calendar.run_" + data.operation, run.id)
    return {"state": run.state, "version": run.version}


@action("calendar_events", CalendarRange, "calendar:read", mcp=False)
def calendar_events(db, actor, data):
    actor.human()
    tz = zone(data.timezone)
    start = datetime.combine(data.start_date, datetime.min.time(), tzinfo=tz).astimezone(UTC)
    end = datetime.combine(data.end_date, datetime.min.time(), tzinfo=tz).astimezone(UTC)
    events = []

    def add(key, title, source, day=None, instant=None, **extra):
        day = day or instant.astimezone(tz).date()
        if data.start_date <= day < data.end_date:
            events.append(
                {"id": key, "title": title, "source": source, "day": day, "start_at": instant, **extra}
            )

    if "todo" in data.sources:
        query = select(Todo).where(
            Todo.owner_id == actor.user_id,
            Todo.archived_at.is_(None),
            or_(
                (Todo.due_date >= data.start_date) & (Todo.due_date < data.end_date),
                (Todo.due_at >= start) & (Todo.due_at < end),
            ),
        )
        if not data.include_completed:
            query = query.where(Todo.status.not_in(["done", "canceled"]))
        for t in db.scalars(query.limit(5001)):
            add(
                "todo:" + t.id,
                t.title,
                "todo",
                day=t.due_date,
                instant=t.due_at,
                source_id=t.id,
                state=t.status,
                color="blue",
            )
    if "finance" in data.sources:
        query = (
            select(LedgerTransaction)
            .join(Book)
            .where(
                Book.owner_id == actor.user_id,
                LedgerTransaction.business_date >= data.start_date,
                LedgerTransaction.business_date < data.end_date,
                LedgerTransaction.status.in_(["posted", "reversed"]),
                or_(
                    LedgerTransaction.salary_id.is_(None),
                    LedgerTransaction.kind == "reversal",
                ),
            )
        )
        for t in db.scalars(query.limit(5001)):
            add(
                "finance:" + t.id,
                t.merchant or t.category,
                "finance",
                day=t.business_date,
                instant=t.occurred_at,
                source_id=t.id,
                state=t.status,
                color="amber",
                amount=ledger.formatted(t.amount, t.currency),
                currency=t.currency,
                kind=t.kind,
            )
    if "salary" in data.sources:
        query = (
            select(Salary)
            .join(Book)
            .where(
                Book.owner_id == actor.user_id,
                Salary.pay_date >= data.start_date,
                Salary.pay_date < data.end_date,
            )
        )
        for salary in db.scalars(query.limit(5001)):
            add(
                "salary:" + salary.id,
                salary.period + " · " + salary.title,
                "salary",
                day=salary.pay_date,
                salary_id=salary.id,
                state=salary.state,
                color="sage",
                amount=ledger.formatted(salary.net_amount, salary.currency),
                currency=salary.currency,
            )
    rows = db.scalars(select(CalendarSchedule).where(CalendarSchedule.owner_id == actor.user_id)).all()
    for row in rows:
        d = Definition.model_validate(row.definition)
        source = "salary" if d.salary else "event"
        runs = db.scalars(
            select(ScheduleRun).where(
                ScheduleRun.schedule_id == row.id,
                ScheduleRun.scheduled_at >= start - timedelta(days=8),
                ScheduleRun.scheduled_at < end,
            )
        ).all()
        taken = {r.scheduled_at for r in runs}
        if source in data.sources:
            for run in runs:
                if run.state == "success":
                    continue  # The actual todo/ledger item is the single source of truth.
                add(
                    "run:" + run.id,
                    run.snapshot["title"],
                    source,
                    instant=run.scheduled_at,
                    schedule_id=row.id,
                    run_id=run.id,
                    state=run.state,
                    color=d.color,
                    amount=None,
                    currency=run.snapshot.get("entry", {}).get("currency")
                    if run.snapshot.get("entry")
                    else None,
                )
        if row.archived_at or row.paused or source not in data.sources:
            continue
        for instant in occurrences(d, start - timedelta(days=8), end + timedelta(days=1)):
            if instant in taken or (
                d.action_kind != "event" and (row.next_run_at is None or instant < row.next_run_at)
            ):
                continue
            end_at = instant + timedelta(minutes=d.duration_minutes)
            event_start = max(instant, start) if end_at > start else instant
            add(
                row.id + ":" + instant.isoformat(),
                d.title,
                source,
                day=instant.astimezone(zone(d.timezone)).date() if d.all_day else None,
                instant=event_start,
                original_start=instant,
                end_at=end_at,
                all_day=d.all_day,
                schedule_id=row.id,
                state="planned" if d.action_kind != "event" else "event",
                color=d.color,
                location=d.location,
                amount=payroll.calculate(d.salary)["net_amount"]
                if d.salary
                else d.entry.amount
                if d.entry
                else None,
                currency=d.salary.currency if d.salary else d.entry.currency if d.entry else None,
            )
    if len(events) > 5000:
        raise Problem("calendar_limit", "当前范围超过 5000 项，请缩短日历范围或减少来源")
    return {
        "items": sorted(events, key=lambda e: (e["day"], str(e["start_at"] or ""), e["id"])),
        "timezone": data.timezone,
        "scheduler_enabled": scheduler_enabled(),
    }
