"""Salary drafts, human confirmation and direct allocation to personal asset accounts."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import func, select

from . import ledger
from .actions import Input, Page, action
from .common import Problem, audit, expected, fields
from .models import Book, LedgerTransaction, Outbox, Salary, SalaryContribution, ScheduleRun, now

BENEFITS = {"provident": "公积金", "pension": "养老保险", "medical": "医保"}
CONTRIBUTION_AMOUNTS = ("employee_amount", "employer_amount", "employee_credit", "employer_credit")


class SalaryLine(Input):
    name: str = Field(min_length=1, max_length=80)
    amount: str


class BenefitConfig(Input):
    kind: Literal["provident", "pension", "medical"]
    employee_base: str = "0"
    employer_base: str = "0"
    employee_rate: str = "0"
    employer_rate: str = "0"
    employee_credit_rate: str = "0"
    employer_credit_rate: str = "0"
    employee_amount_override: str | None = None
    employer_amount_override: str | None = None
    credit_account_id: str | None = None


class SalaryConfig(Input):
    book_id: str
    account_id: str
    currency: str = "CNY"
    base_salary: str = "0"
    allowances: list[SalaryLine] = Field(default_factory=list, max_length=30)
    deductions: list[SalaryLine] = Field(default_factory=list, max_length=30)
    tax: str = "0"
    benefits: list[BenefitConfig] = Field(default_factory=list, max_length=3)
    net_override: str | None = None
    adjustment_note: str = Field(default="", max_length=1000)
    note: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def unique_benefits(self):
        if len({b.kind for b in self.benefits}) != len(self.benefits):
            raise ValueError("每种缴纳项目只能添加一次")
        return self


class SalaryData(Input):
    title: str = Field(min_length=1, max_length=200)
    period: str = Field(pattern=r"^(20\d{2}|21\d{2}|2200)-(0[1-9]|1[0-2])$")
    pay_date: date
    config: SalaryConfig


class SalarySave(SalaryData):
    salary_id: str | None = None
    expected_version: int | None = Field(default=None, ge=1)


class SalaryConfirm(SalaryData):
    salary_id: str
    expected_version: int = Field(ge=1)


class SalaryID(Input):
    salary_id: str


class SalaryChange(SalaryID):
    expected_version: int = Field(ge=1)
    operation: Literal["cancel", "reverse"]
    reason: str = Field(min_length=1, max_length=1000)
    business_date: date | None = None


class SalaryFilter(Page):
    book_id: str | None = None
    state: Literal["pending", "confirmed", "canceled", "reversed"] | None = None
    start_date: date | None = None
    end_date: date | None = None


class BenefitRange(Input):
    book_id: str | None = None
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def valid_range(self):
        if not 0 < (self.end_date - self.start_date).days <= 3660:
            raise ValueError("统计范围为 1–3660 天，结束日期不含当天")
        return self


def rate(value):
    try:
        number = Decimal(value)
        if not number.is_finite() or not 0 <= number <= 100 or number.as_tuple().exponent < -6:
            raise ValueError
        return number
    except InvalidOperation, ValueError:
        raise Problem("invalid_rate", "比例应为 0–100 之间、最多六位小数的百分比") from None


def nonnegative(value, currency):
    amount = ledger.money(value, currency, positive=False)
    if amount < 0:
        raise Problem("negative_salary_amount", "工资、补贴、扣款和缴纳金额不能为负数")
    return amount


def benefit_amounts(benefit, currency):
    quantum = Decimal(1).scaleb(-ledger.CURRENCIES.get(currency, 2))
    values = {}
    for side in ("employee", "employer"):
        base = nonnegative(getattr(benefit, side + "_base"), currency)
        computed = (base * rate(getattr(benefit, side + "_rate")) / 100).quantize(quantum, ROUND_HALF_UP)
        override = getattr(benefit, side + "_amount_override")
        amount = nonnegative(override, currency) if override is not None else computed
        credit = (amount * rate(getattr(benefit, side + "_credit_rate")) / 100).quantize(
            quantum, ROUND_HALF_UP
        )
        values[side + "_amount"], values[side + "_credit"] = amount, credit
        values[side + "_calculated"] = computed
    return values


def calculate(config):
    c = config.currency
    base = nonnegative(config.base_salary, c)
    allowances = sum((nonnegative(line.amount, c) for line in config.allowances), Decimal(0))
    deductions = sum((nonnegative(line.amount, c) for line in config.deductions), Decimal(0))
    tax = nonnegative(config.tax, c)
    benefits = [{"kind": b.kind, **benefit_amounts(b, c)} for b in config.benefits]
    employee = sum((b["employee_amount"] for b in benefits), Decimal(0))
    employer = sum((b["employer_amount"] for b in benefits), Decimal(0))
    credited = sum((b["employee_credit"] + b["employer_credit"] for b in benefits), Decimal(0))
    gross = nonnegative(str(base + allowances), c)
    estimated = gross - deductions - tax - employee
    if estimated < 0:
        raise Problem("salary_overdeducted", "扣款、个人缴纳与个税合计不能超过应发工资")
    net = nonnegative(config.net_override, c) if config.net_override is not None else estimated
    difference = net - estimated
    if difference and not config.adjustment_note:
        raise Problem("salary_adjustment_reason", "实发工资与计算结果不同时，请填写差额说明")
    total = nonnegative(str(net + credited), c)
    totals = {
        "base_salary": base,
        "allowances": allowances,
        "gross_amount": gross,
        "deductions": deductions,
        "tax": tax,
        "employee_amount": employee,
        "employer_amount": employer,
        "calculated_net": estimated,
        "net_amount": net,
        "adjustment": difference,
        "credited_amount": credited,
        "ledger_income": total,
    }
    return {k: ledger.formatted(v, c) for k, v in totals.items()} | {
        "benefits": [
            {k: v if k == "kind" else ledger.formatted(v, c) for k, v in b.items()} for b in benefits
        ]
    }


def validate_resources(db, actor, config):
    ledger.get_book(db, actor, config.book_id, "finance:write")
    account = ledger.get_account(db, config.book_id, config.account_id)
    if account.kind != "asset" or account.benefit_kind or account.currency != config.currency:
        raise Problem("invalid_salary_account", "请选择同币种的普通资产账户接收实发工资")
    totals = calculate(config)
    for b in config.benefits:
        if (rate(b.employee_credit_rate) or rate(b.employer_credit_rate)) and not b.credit_account_id:
            raise Problem("credit_account_required", "入个人账户的比例大于零时，请选择对应的公积金或社保账户")
        if b.credit_account_id:
            target = ledger.get_account(db, config.book_id, b.credit_account_id)
            if (
                target.kind != "asset"
                or target.currency != config.currency
                or target.benefit_kind != b.kind
                or target.id == account.id
            ):
                raise Problem(
                    "invalid_benefit_account", "请选择同账本、同币种且类型匹配的公积金或社保资产账户"
                )
    return totals


def salary_dict(db, row, *, detail=False):
    result = fields(
        row,
        "id",
        "title",
        "book_id",
        "period",
        "pay_date",
        "currency",
        "state",
        "version",
        "totals",
        "confirmed_at",
        "reversal_date",
        "change_reason",
        "created_at",
        "updated_at",
    )
    result["schedule_id"] = db.get(ScheduleRun, row.run_id).schedule_id if row.run_id else None
    if detail:
        result["config"] = row.config
        result["transactions"] = [
            ledger.transaction_dict(t)
            for t in db.scalars(
                select(LedgerTransaction)
                .where(LedgerTransaction.salary_id == row.id)
                .order_by(LedgerTransaction.created_at)
            )
        ]
    return result


def get_salary(db, actor, salary_id, *, write=False):
    actor.human()
    row = db.scalar(select(Salary).join(Book).where(Salary.id == salary_id, Book.owner_id == actor.user_id))
    if not row:
        raise Problem("not_found", "工资单不存在", 404)
    ledger.get_book(db, actor, row.book_id, "finance:write" if write else "finance:read")
    if write:
        # All ledger writers take the book lock first. Never invert this order during confirmation/reversal.
        db.scalar(select(Book).where(Book.id == row.book_id).with_for_update())
        db.refresh(row, with_for_update=True)
    return row


def fill_salary(db, actor, data, *, row=None, run_id=None):
    totals = validate_resources(db, actor, data.config)
    if row is not None:
        if row.state != "pending":
            raise Problem("salary_not_pending", "只有待确认工资单可以修改或确认", 409)
        if row.book_id != data.config.book_id:
            raise Problem("salary_book_immutable", "已有工资单不能更换账本")
        row.version += 1
    else:
        row = Salary(book_id=data.config.book_id, run_id=run_id)
        db.add(row)
    row.title, row.period, row.pay_date = data.title, data.period, data.pay_date
    row.config, row.totals = data.config.model_dump(mode="json"), totals
    row.currency = data.config.currency
    row.net_amount, row.credited_amount = Decimal(totals["net_amount"]), Decimal(totals["credited_amount"])
    row.updated_at = now()
    db.flush()
    audit(
        db,
        actor,
        "finance.salary_prefilled" if run_id else "finance.salary_saved",
        row.id,
        version=row.version,
    )
    return row


@action("finance_preview_salary", SalaryConfig, "finance:read", mcp=False)
def preview(db, actor, data):
    actor.human()
    return validate_resources(db, actor, data)


@action("finance_save_salary", SalarySave, "finance:write", write=True, mcp=False)
def save_salary(db, actor, data):
    actor.human()
    row = get_salary(db, actor, data.salary_id, write=True) if data.salary_id else None
    if row:
        expected(row, data.expected_version)
    row = fill_salary(db, actor, data, row=row)
    return salary_dict(db, row, detail=True)


@action("finance_confirm_salary", SalaryConfirm, "finance:write", write=True, mcp=False)
def confirm_salary(db, actor, data):
    actor.human()
    row = get_salary(db, actor, data.salary_id, write=True)
    expected(row, data.expected_version)
    row = fill_salary(db, actor, data, row=row)
    config, totals = data.config, row.totals
    allocations = [(ledger.get_account(db, row.book_id, config.account_id), row.net_amount)]
    for b, values in zip(config.benefits, totals["benefits"], strict=True):
        values = {key: Decimal(values[key]) for key in CONTRIBUTION_AMOUNTS}
        credit = values["employee_credit"] + values["employer_credit"]
        if credit:
            allocations.append((ledger.get_account(db, row.book_id, b.credit_account_id), credit))
        db.add(SalaryContribution(salary_id=row.id, kind=b.kind, currency=row.currency, **values))
    total = Decimal(totals["ledger_income"])
    if total:
        tx = LedgerTransaction(
            book_id=row.book_id,
            salary_id=row.id,
            business_date=row.pay_date,
            kind="income",
            account_id=config.account_id,
            amount=total,
            currency=row.currency,
            category="工资分配",
            merchant=f"{row.period} · {row.title}"[:200],
            note=config.note,
            created_by=actor.id,
        )
        db.add(tx)
        db.flush()
        income = ledger.internal_account(db, row.book_id, "income", "income:工资分配", row.currency)
        ledger.make_postings(db, tx, [(a, value) for a, value in allocations if value] + [(income, -total)])
        db.add(Outbox(kind="transaction", object_id=tx.id, version=tx.version))
        audit(db, actor, "finance.posted", tx.id, salary_id=row.id)
    row.state, row.confirmed_at = "confirmed", now()
    audit(db, actor, "finance.salary_confirmed", row.id, version=row.version)
    db.flush()
    return salary_dict(db, row, detail=True)


@action("finance_get_salary", SalaryID, "finance:read", mcp=False)
def salary_detail(db, actor, data):
    return salary_dict(db, get_salary(db, actor, data.salary_id), detail=True)


@action("finance_change_salary", SalaryChange, "finance:write", write=True, mcp=False)
def change_salary(db, actor, data):
    row = get_salary(db, actor, data.salary_id, write=True)
    expected(row, data.expected_version)
    if data.operation == "cancel":
        if row.state != "pending":
            raise Problem("salary_not_pending", "只有待确认工资单可以取消", 409)
        row.state = "canceled"
    else:
        if row.state != "confirmed" or not data.business_date:
            raise Problem("salary_cannot_reverse", "只能冲销已确认工资，且须指定冲销业务日期", 409)
        for tx in db.scalars(select(LedgerTransaction).where(LedgerTransaction.salary_id == row.id)).all():
            ledger.reverse_entry(
                db,
                actor,
                ledger.Reverse(
                    transaction_id=tx.id,
                    expected_version=tx.version,
                    business_date=data.business_date,
                    reason=data.reason,
                ),
                salary_id=row.id,
            )
        row.state, row.reversal_date = "reversed", data.business_date
    row.change_reason, row.updated_at, row.version = data.reason, now(), row.version + 1
    audit(db, actor, "finance.salary_" + data.operation, row.id, reason=data.reason)
    db.flush()
    return salary_dict(db, row, detail=True)


@action("finance_list_salaries", SalaryFilter, "finance:read", mcp=False)
def list_salaries(db, actor, data):
    actor.human()
    query = select(Salary).join(Book).where(Book.owner_id == actor.user_id)
    if data.book_id:
        ledger.get_book(db, actor, data.book_id)
        query = query.where(Salary.book_id == data.book_id)
    if data.state:
        query = query.where(Salary.state == data.state)
    if data.start_date:
        query = query.where(Salary.pay_date >= data.start_date)
    if data.end_date:
        query = query.where(Salary.pay_date < data.end_date)
    count = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(Salary.pay_date.desc(), Salary.id).offset(data.offset).limit(data.limit))
    return {"items": [salary_dict(db, row) for row in rows], "total": count}


@action("finance_contributions", BenefitRange, "finance:read", mcp=False)
def contribution_summary(db, actor, data):
    actor.human()
    query = (
        select(SalaryContribution)
        .join(Salary)
        .join(Book)
        .where(
            Book.owner_id == actor.user_id,
            Salary.state == "confirmed",
            Salary.pay_date >= data.start_date,
            Salary.pay_date < data.end_date,
        )
    )
    if data.book_id:
        ledger.get_book(db, actor, data.book_id)
        query = query.where(Salary.book_id == data.book_id)
    sub = query.subquery()
    totals = (
        db.execute(
            select(
                sub.c.kind,
                sub.c.currency,
                *(func.sum(sub.c[k]).label(k) for k in CONTRIBUTION_AMOUNTS),
                func.count().label("count"),
            ).group_by(sub.c.kind, sub.c.currency)
        )
        .mappings()
        .all()
    )
    return {
        "totals": [
            dict(r) | {k: ledger.formatted(r[k], r["currency"]) for k in CONTRIBUTION_AMOUNTS} for r in totals
        ],
        "basis": "按已确认工资的发薪日期统计；待确认、已取消和已冲销工资不计入，期初余额不计入缴纳金额",
    }
