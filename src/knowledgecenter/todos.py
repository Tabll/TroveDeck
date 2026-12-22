from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator
from sqlalchemy import Date, func, or_, select

from .actions import Empty, Input, Page, action
from .common import Problem, audit, expected, fields, scope_query
from .config import settings
from .models import Todo, TodoEvent, TodoList, TodoRun, now, uid

TODO_FIELDS = (
    "id",
    "list_id",
    "parent_id",
    "title",
    "description",
    "tags",
    "priority",
    "status",
    "version",
    "due_date",
    "due_at",
    "timezone",
    "assignee_type",
    "assignee_id",
    "archived_at",
    "completed_at",
    "created_by",
    "updated_by",
    "generation",
    "current_run_id",
    "created_at",
    "updated_at",
)
Status = Literal["todo", "in_progress", "blocked", "done", "canceled"]


class ListCreate(Input):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(default="#2b6e5f", pattern=r"^#[0-9a-fA-F]{6}$")


class TodoCreate(Input):
    list_id: str
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=10000)
    parent_id: str | None = None
    tags: list[str] = Field(default_factory=list, max_length=20)
    priority: int = Field(default=1, ge=0, le=3)
    due_date: date | None = None
    due_at: datetime | None = None
    timezone: str = "Asia/Shanghai"
    assignee_type: Literal["human", "ai"] = "human"
    assignee_id: str | None = None

    @model_validator(mode="after")
    def validate_time(self):
        if self.due_date and self.due_at:
            raise ValueError("截止日期与时刻只能指定一种")
        if self.due_at and self.due_at.tzinfo is None:
            raise ValueError("截止时刻必须含时区")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("无效时区") from None
        if any(len(tag) > 80 for tag in self.tags):
            raise ValueError("标签最长 80 字符")
        return self


class TodoID(Input):
    item_id: str


class TodoUpdate(TodoCreate):
    item_id: str
    expected_version: int = Field(ge=1)
    archived: bool = False


class TodoFilter(Page):
    list_id: str | None = None
    status: Status | None = None
    view: Literal["all", "today", "week", "overdue", "completed", "inbox"] = "all"
    query: str = Field(default="", max_length=300)
    priority: int | None = Field(default=None, ge=0, le=3)
    assignee_type: Literal["human", "ai"] | None = None
    include_archived: bool = False
    tag: str | None = Field(default=None, max_length=80)


class StatusChange(TodoID):
    expected_version: int = Field(ge=1)
    status: Status
    result: str = Field(default="", max_length=10000)
    complete_children: bool = False
    take_over: bool = False
    run_id: str | None = None
    generation: int | None = None


class NoteCreate(TodoID):
    expected_version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=10000)


class Claim(TodoID):
    expected_version: int = Field(ge=1)


class Progress(TodoID):
    outcome: Literal["progress", "unknown", "late_result"] = "progress"
    run_id: str
    generation: int
    text: str = Field(min_length=1, max_length=10000)


def get_list(db, actor, list_id, permission):
    row = db.get(TodoList, list_id)
    if not row or row.owner_id != actor.user_id:
        raise Problem("not_found", "清单不存在", 404)
    actor.check(permission, row.id)
    return row


def get_item(db, actor, item_id, permission="todo:read", lock=False):
    query = select(Todo).where(Todo.id == item_id, Todo.owner_id == actor.user_id)
    item = db.scalar(query.with_for_update() if lock else query)
    if not item:
        raise Problem("not_found", "待办不存在", 404)
    actor.check(permission, item.list_id)
    return item


def item_dict(item):
    result = fields(item, *TODO_FIELDS)
    today = now().astimezone(ZoneInfo(item.timezone)).date()
    result["overdue"] = item.status not in {"done", "canceled"} and bool(
        (item.due_date and item.due_date < today) or (item.due_at and item.due_at < now())
    )
    return result


def event(db, actor, item, kind, text=""):
    db.add(TodoEvent(todo_id=item.id, actor_id=actor.id, kind=kind, text=text, version=item.version))
    audit(db, actor, "todo." + kind, item.id, version=item.version)


def touch(item, actor):
    item.version += 1
    item.updated_at, item.updated_by = now(), actor.id


def invalidate_run(db, item):
    if item.current_run_id:
        run = db.get(TodoRun, item.current_run_id)
        if run and run.state == "running":
            run.state = "needs_review"
        item.current_run_id = None
    item.generation += 1


@action("todo_list_lists", Empty, "todo:read", description="列出有权限的待办清单")
def list_lists(db, actor, data):
    query = scope_query(
        select(TodoList).where(TodoList.owner_id == actor.user_id), TodoList.id, actor, "todo:read"
    )
    return {
        "items": [
            fields(x, "id", "name", "color", "archived") for x in db.scalars(query.order_by(TodoList.name))
        ]
    }


@action("todo_create_list", ListCreate, "todo:write", write=True, mcp=False)
def create_list(db, actor, data):
    actor.check("todo:write")
    row = TodoList(owner_id=actor.user_id, **data.model_dump())
    db.add(row)
    db.flush()
    audit(db, actor, "todo.list_create", row.id)
    return fields(row, "id", "name", "color", "archived")


@action(
    "todo_create_item",
    TodoCreate,
    "todo:write",
    write=True,
    description="创建待办；日期型截止不会在当天零点逾期",
)
def create_item(db, actor, data):
    get_list(db, actor, data.list_id, "todo:write")
    if data.parent_id:
        parent = get_item(db, actor, data.parent_id, "todo:write", lock=True)
        if parent.parent_id or parent.list_id != data.list_id:
            raise Problem("invalid_parent", "仅支持同清单的一层子事项")
    item = Todo(owner_id=actor.user_id, created_by=actor.id, updated_by=actor.id, **data.model_dump())
    db.add(item)
    db.flush()
    event(db, actor, item, "created")
    return item_dict(item)


def filtered(actor, data):
    query = scope_query(select(Todo).where(Todo.owner_id == actor.user_id), Todo.list_id, actor, "todo:read")
    if data.list_id:
        query = query.where(Todo.list_id == data.list_id)
    if not data.include_archived:
        query = query.where(Todo.archived_at.is_(None))
    if data.status:
        query = query.where(Todo.status == data.status)
    if data.query:
        pattern = "%" + data.query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(
            or_(Todo.title.ilike(pattern, escape="\\"), Todo.description.ilike(pattern, escape="\\"))
        )
    if data.priority is not None:
        query = query.where(Todo.priority == data.priority)
    if data.assignee_type:
        query = query.where(Todo.assignee_type == data.assignee_type)
    if data.tag:
        query = query.where(Todo.tags.contains([data.tag]))
    local_today = func.timezone(Todo.timezone, func.now()).cast(Date)
    due_today = func.timezone(Todo.timezone, Todo.due_at).cast(Date)
    if data.view == "overdue":
        query = query.where(
            Todo.status.not_in(["done", "canceled"]), or_(Todo.due_date < local_today, Todo.due_at < now())
        )
    elif data.view in {"today", "week"}:
        end = local_today + (7 if data.view == "week" else 1)
        query = query.where(
            Todo.status.not_in(["done", "canceled"]),
            or_(
                (Todo.due_date >= local_today) & (Todo.due_date < end),
                (due_today >= local_today) & (due_today < end),
            ),
        )
    elif data.view == "completed":
        query = query.where(Todo.status == "done")
    elif data.view == "inbox":
        query = query.where(
            Todo.status.not_in(["done", "canceled"]),
            Todo.list_id.in_(
                select(TodoList.id).where(TodoList.owner_id == actor.user_id, TodoList.name == "收集箱")
            ),
        )
    return query


@action("todo_list_items", TodoFilter, "todo:read", description="按状态、日期、清单和关键词分页精确查询待办")
def list_items(db, actor, data):
    query = filtered(actor, data)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(
        query.order_by(Todo.priority.desc(), Todo.updated_at.desc(), Todo.id)
        .limit(data.limit)
        .offset(data.offset)
    )
    return {
        "items": [item_dict(x) for x in items],
        "total": total,
        "offset": data.offset,
        "limit": data.limit,
    }


@action("todo_get_item", TodoID, "todo:read", description="读取待办当前版本与处理记录")
def detail(db, actor, data):
    item = get_item(db, actor, data.item_id)
    result = item_dict(item)
    result["events"] = [
        fields(x, "id", "actor_id", "kind", "text", "version", "created_at")
        for x in db.scalars(
            select(TodoEvent)
            .where(TodoEvent.todo_id == item.id)
            .order_by(TodoEvent.created_at.desc())
            .limit(100)
        )
    ]
    result["children"] = [item_dict(x) for x in db.scalars(select(Todo).where(Todo.parent_id == item.id))]
    result["runs"] = [
        fields(x, "id", "actor_id", "generation", "lease_until", "state", "result")
        for x in db.scalars(
            select(TodoRun).where(TodoRun.todo_id == item.id).order_by(TodoRun.created_at.desc()).limit(20)
        )
    ]
    return result


@action(
    "todo_update_item",
    TodoUpdate,
    "todo:write",
    write=True,
    description="更新待办，必须提供当前 expected_version",
)
def update_item(db, actor, data):
    item = get_item(db, actor, data.item_id, "todo:write", lock=True)
    expected(item, data.expected_version)
    get_list(db, actor, data.list_id, "todo:write")
    if data.parent_id == item.id:
        raise Problem("invalid_parent", "不能成为自身子事项")
    if data.parent_id:
        parent = get_item(db, actor, data.parent_id, "todo:write")
        if (
            parent.parent_id
            or parent.list_id != data.list_id
            or db.scalar(select(Todo.id).where(Todo.parent_id == item.id).limit(1))
        ):
            raise Problem("invalid_parent", "仅支持同清单的一层子事项")
    if item.current_run_id:
        if actor.kind != "human":
            raise Problem("run_active", "执行期间由本人接手后编辑", 409)
        invalidate_run(db, item)
    if item.list_id != data.list_id:
        for child in db.scalars(select(Todo).where(Todo.parent_id == item.id).with_for_update()):
            child.list_id = data.list_id
            invalidate_run(db, child)
            touch(child, actor)
            event(db, actor, child, "moved")
    for key, value in data.model_dump(exclude={"item_id", "expected_version", "archived"}).items():
        setattr(item, key, value)
    item.archived_at = now() if data.archived else None
    touch(item, actor)
    event(db, actor, item, "updated")
    return item_dict(item)


def active_run(db, item, actor, run_id, generation):
    run = db.get(TodoRun, run_id) if run_id else None
    if (
        not run
        or run.id != item.current_run_id
        or run.todo_id != item.id
        or run.actor_id != actor.id
        or run.generation != generation
        or item.generation != generation
        or run.state != "running"
        or run.lease_until <= now()
    ):
        raise Problem("stale_execution", "执行许可已失效，需核对外部结果", 409)
    return run


@action(
    "todo_set_status",
    StatusChange,
    "todo:write",
    write=True,
    description="完成、取消或重开待办；不撤回已发生的外部动作",
)
def set_status(db, actor, data):
    item = get_item(db, actor, data.item_id, "todo:write", lock=True)
    expected(item, data.expected_version)
    run = None
    if item.current_run_id:
        if actor.kind == "human" and data.take_over:
            invalidate_run(db, item)
        else:
            run = active_run(db, item, actor, data.run_id, data.generation)
    transitions = {
        "todo": {"todo", "in_progress", "done", "canceled"},
        "in_progress": {"in_progress", "blocked", "done", "canceled"},
        "blocked": {"blocked", "in_progress", "done", "canceled"},
        "done": {"done", "todo"},
        "canceled": {"canceled", "todo"},
    }
    if data.status not in transitions[item.status]:
        raise Problem("invalid_transition", "不支持此状态变化")
    if data.status == "blocked" and not data.result:
        raise Problem("result_required", "请说明受阻原因")
    if actor.kind in {"ai", "assistant"} and data.status == "done" and not data.result:
        raise Problem("result_required", "AI 完成待办需要结果摘要")
    if data.complete_children and data.status == "done":
        children = db.scalars(
            select(Todo)
            .where(Todo.parent_id == item.id, Todo.status.not_in(["done", "canceled"]))
            .with_for_update()
        )
        for child in children:
            actor.check("todo:write", child.list_id)
            if child.current_run_id and actor.kind != "human":
                raise Problem("child_running", "子事项有独立执行，不能批量覆盖", 409)
            invalidate_run(db, child)
            child.status, child.completed_at = "done", now()
            touch(child, actor)
            event(db, actor, child, "done", data.result)
    item.status = data.status
    item.completed_at = now() if data.status == "done" else None
    if run and data.status in {"done", "canceled", "blocked"}:
        run.state, run.result = data.status, data.result
        item.current_run_id = None
        item.generation += 1
    touch(item, actor)
    event(db, actor, item, data.status, data.result)
    return item_dict(item)


@action(
    "todo_add_note",
    NoteCreate,
    "todo:write",
    write=True,
    description="追加处理记录，不改变执行结果或业务权限",
)
def add_note(db, actor, data):
    item = get_item(db, actor, data.item_id, "todo:write", lock=True)
    expected(item, data.expected_version)
    touch(item, actor)
    event(db, actor, item, "note", data.text)
    return item_dict(item)


@action("todo_summary", Empty, "todo:read", description="使用完整 SQL 匹配集统计今日、逾期与状态数量")
def summary(db, actor, data):
    result = {
        "timezone": actor.timezone,
        "date": now().astimezone(ZoneInfo(actor.timezone)).date().isoformat(),
    }
    for view in ["today", "week", "overdue", "completed"]:
        result[view] = db.scalar(
            select(func.count()).select_from(filtered(actor, TodoFilter(view=view)).subquery())
        )
    query = scope_query(
        select(Todo.status, func.count()).where(Todo.owner_id == actor.user_id, Todo.archived_at.is_(None)),
        Todo.list_id,
        actor,
        "todo:read",
    )
    result["statuses"] = dict(db.execute(query.group_by(Todo.status)).all())
    return result


@action(
    "todo_claim_item",
    Claim,
    "todo:execute",
    write=True,
    description="原子领取，返回 run_id、执行代次与租约；分配不自动运行 AI",
)
def claim(db, actor, data):
    item = get_item(db, actor, data.item_id, "todo:execute", lock=True)
    expected(item, data.expected_version)
    if item.status in {"done", "canceled"}:
        raise Problem("task_closed", "事项已结束", 409)
    if item.current_run_id:
        old = db.get(TodoRun, item.current_run_id)
        raise Problem(
            "needs_review" if old.state != "running" or old.lease_until <= now() else "already_claimed",
            "事项已被领取；租约失效时需本人接手核对后重开",
            409,
        )
    item.generation += 1
    run = TodoRun(
        id=uid(),
        todo_id=item.id,
        actor_id=actor.id,
        generation=item.generation,
        lease_until=now() + timedelta(seconds=settings().lease_seconds),
    )
    db.add(run)
    item.current_run_id, item.status = run.id, "in_progress"
    touch(item, actor)
    event(db, actor, item, "claimed")
    return {**item_dict(item), "run_id": run.id, "lease_until": run.lease_until.isoformat()}


@action(
    "todo_report_progress", Progress, "todo:execute", write=True, description="验证执行代次、回写进度并续租"
)
def report_progress(db, actor, data):
    item = get_item(db, actor, data.item_id, "todo:execute", lock=True)
    if data.outcome == "late_result":
        run = db.get(TodoRun, data.run_id)
        if not run or run.todo_id != item.id or run.actor_id != actor.id or run.generation != data.generation:
            raise Problem("forbidden", "执行记录不属于当前客户端", 403)
        event(db, actor, item, "late_result", data.text)
        return {**item_dict(item), "accepted_as_note": True, "requires_human_review": True}
    run = active_run(db, item, actor, data.run_id, data.generation)
    if data.outcome == "unknown":
        run.state, run.result, item.status = "needs_review", data.text, "blocked"
        touch(item, actor)
        event(db, actor, item, "needs_review", data.text)
        return {**item_dict(item), "requires_human_review": True}
    run.lease_until = now() + timedelta(seconds=settings().lease_seconds)
    run.result = data.text
    touch(item, actor)
    event(db, actor, item, "progress", data.text)
    return {**item_dict(item), "lease_until": run.lease_until.isoformat()}
