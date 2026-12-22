from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import Field
from sqlalchemy import func, select

from . import candidates
from .actions import Empty, Input, Page, action
from .common import Problem, audit, expected, fields, scope_query
from .models import (
    Account,
    Book,
    CalendarSchedule,
    LedgerTransaction,
    Outbox,
    Posting,
    ScheduleRun,
)

CURRENCIES = {
    "CNY": 2,
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "HKD": 2,
    "JPY": 0,
    "KRW": 0,
    "SGD": 2,
    "AUD": 2,
    "CAD": 2,
    "CHF": 2,
    "TWD": 2,
    "KWD": 3,
}
TX_FIELDS = (
    "id",
    "book_id",
    "business_date",
    "occurred_at",
    "kind",
    "status",
    "merchant",
    "note",
    "amount",
    "currency",
    "account_id",
    "counter_account_id",
    "category",
    "tags",
    "project",
    "original_id",
    "salary_id",
    "version",
    "created_at",
    "created_by",
)


def money(value, currency, *, positive=True):
    if currency not in CURRENCIES:
        raise Problem("invalid_currency", "暂不支持该币种")
    try:
        amount = Decimal(value)
        if not amount.is_finite() or abs(amount) >= Decimal("1000000000000000"):
            raise ValueError
        if amount != amount.quantize(Decimal(1).scaleb(-CURRENCIES[currency])):
            raise Problem("amount_precision", "金额小数位超过币种精度")
        if positive and amount <= 0:
            raise Problem("amount_positive", "金额须大于零")
        return amount
    except InvalidOperation, ValueError, TypeError:
        raise Problem("invalid_amount", "金额必须是有效十进制字符串") from None


def formatted(value, currency):
    return f"{value:.{CURRENCIES.get(currency, 2)}f}"


class BookCreate(Input):
    name: str = Field(min_length=1, max_length=120)
    currency: str = "CNY"


class AccountCreate(Input):
    book_id: str
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["asset", "liability"] = "asset"
    currency: str = "CNY"
    benefit_kind: Literal["provident", "pension", "medical"] | None = None
    opening_balance: str = "0"
    opening_date: date


class Entry(Input):
    book_id: str
    business_date: date
    occurred_at: datetime | None = None
    kind: Literal["expense", "income", "transfer", "refund", "adjustment"]
    account_id: str
    amount: str
    currency: str = "CNY"
    counter_account_id: str | None = None
    target_amount: str | None = None
    fee: str = "0"
    category: str = Field(default="其他", min_length=1, max_length=120)
    merchant: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=10000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    project: str = Field(default="", max_length=120)
    original_id: str | None = None


class TransactionID(Input):
    transaction_id: str


class Commit(TransactionID):
    expected_version: int = Field(ge=1)


class Reverse(Commit):
    reason: str = Field(min_length=1, max_length=1000)
    business_date: date


class FinanceFilter(Page):
    book_id: str | None = None
    account_id: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    currency: str | None = None
    category: str | None = None
    project: str | None = None
    query: str = Field(default="", max_length=200)
    status: Literal["posted", "draft", "reversed"] | None = None


def get_book(db, actor, book_id, permission="finance:read"):
    book = db.get(Book, book_id)
    if not book or book.owner_id != actor.user_id:
        raise Problem("not_found", "账本不存在", 404)
    actor.check(permission, book.id)
    return book


def get_account(db, book_id, account_id):
    account = db.get(Account, account_id)
    if (
        not account
        or account.book_id != book_id
        or account.archived
        or account.kind not in {"asset", "liability"}
    ):
        raise Problem("invalid_account", "账户不可用")
    return account


def internal_account(db, book_id, kind, name, currency):
    query = select(Account).where(
        Account.book_id == book_id, Account.kind == kind, Account.name == name, Account.currency == currency
    )
    account = db.scalar(query)
    if not account:
        account = Account(book_id=book_id, kind=kind, name=name, currency=currency)
        db.add(account)
        db.flush()
    return account


def transaction_dict(row):
    result = fields(row, *TX_FIELDS)
    result["amount"] = formatted(row.amount, row.currency)
    return result


def get_transaction(db, actor, transaction_id, permission="finance:read", lock=False):
    query = (
        select(LedgerTransaction)
        .join(Book)
        .where(LedgerTransaction.id == transaction_id, Book.owner_id == actor.user_id)
    )
    row = db.scalar(query.with_for_update(of=LedgerTransaction) if lock else query)
    if not row:
        raise Problem("not_found", "交易不存在", 404)
    actor.check(permission, row.book_id)
    return row


def make_postings(db, row, lines):
    totals = {}
    for account, amount in lines:
        if account.book_id != row.book_id:
            raise Problem("invalid_account", "账户不属于该账本")
        totals[account.currency] = totals.get(account.currency, Decimal(0)) + amount
    if any(value != 0 for value in totals.values()) or len(lines) < 2:
        raise Problem("unbalanced_postings", "交易分录不平衡")
    for account, amount in lines:
        db.add(
            Posting(transaction_id=row.id, account_id=account.id, currency=account.currency, amount=amount)
        )


@action("finance_list_books", Empty, "finance:read", description="列出获准账本，供账户查询及待核对候选使用")
def list_books(db, actor, data):
    query = scope_query(select(Book).where(Book.owner_id == actor.user_id), Book.id, actor, "finance:read")
    return {"items": [fields(x, "id", "name", "currency", "timezone") for x in db.scalars(query)]}


@action("finance_create_book", BookCreate, "finance:write", write=True, mcp=False)
def create_book(db, actor, data):
    actor.check("finance:write")
    money("0", data.currency, positive=False)
    row = Book(owner_id=actor.user_id, **data.model_dump())
    db.add(row)
    db.flush()
    audit(db, actor, "finance.book_create", row.id)
    return fields(row, "id", "name", "currency")


@action("finance_create_account", AccountCreate, "finance:write", write=True, mcp=False)
def create_account(db, actor, data):
    get_book(db, actor, data.book_id, "finance:write")
    amount = money(data.opening_balance, data.currency, positive=False)
    if data.benefit_kind and (data.kind != "asset" or amount < 0):
        raise Problem("invalid_benefit_account", "公积金和社保账户须为资产，且期初余额不能为负")
    row = Account(**data.model_dump(exclude={"opening_balance", "opening_date"}))
    db.add(row)
    db.flush()
    if amount:
        opening = LedgerTransaction(
            book_id=data.book_id,
            business_date=data.opening_date,
            kind="adjustment",
            account_id=row.id,
            amount=abs(amount),
            currency=row.currency,
            category="期初余额",
            note="账户期初余额",
            created_by=actor.id,
        )
        db.add(opening)
        db.flush()
        equity = internal_account(db, data.book_id, "equity", "期初余额", data.currency)
        signed = -amount if row.kind == "liability" else amount
        make_postings(db, opening, [(row, signed), (equity, -signed)])
        db.add(Outbox(kind="transaction", object_id=opening.id, version=1))
    audit(db, actor, "finance.account_create", row.id)
    return fields(row, "id", "book_id", "name", "kind", "currency", "benefit_kind")


@action(
    "finance_list_accounts", Empty, "finance:read", description="账户列表及由完整已记账分录计算的精确余额"
)
def list_accounts(db, actor, data):
    query = scope_query(
        select(Account)
        .join(Book)
        .where(Book.owner_id == actor.user_id, Account.kind.in_(["asset", "liability"])),
        Book.id,
        actor,
        "finance:read",
    )
    result = []
    for account in db.scalars(query.order_by(Account.name)):
        balance = db.scalar(
            select(func.coalesce(func.sum(Posting.amount), 0))
            .join(LedgerTransaction, Posting.transaction_id == LedgerTransaction.id)
            .where(Posting.account_id == account.id, LedgerTransaction.status.in_(["posted", "reversed"]))
        )
        if account.kind == "liability":
            balance = -balance
        result.append(
            {
                **fields(account, "id", "book_id", "name", "kind", "currency", "archived", "benefit_kind"),
                "balance": formatted(balance, account.currency),
            }
        )
    return {"items": result}


def build_entry(db, actor, data, *, draft=False, existing=None):
    get_book(db, actor, data.book_id, "finance:write")
    # Serialize money-moving business rules per book, including refund totals and internal accounts.
    db.scalar(select(Book).where(Book.id == data.book_id).with_for_update())
    account = get_account(db, data.book_id, data.account_id)
    if account.currency != data.currency:
        raise Problem("currency_mismatch", "交易币种与账户不同")
    if data.occurred_at and data.occurred_at.tzinfo is None:
        raise Problem("timezone_required", "发生时刻需包含时区")
    amount = money(data.amount, data.currency)
    fee = money(data.fee, data.currency, positive=False)
    if fee < 0 or (fee and data.kind != "transfer"):
        raise Problem("invalid_fee", "手续费仅用于转账且不能为负")
    row = existing or LedgerTransaction(
        **data.model_dump(exclude={"target_amount", "fee"}), created_by=actor.id
    )
    row.amount = amount
    row.status = "draft" if draft else "posted"
    row.draft_data = data.model_dump(mode="json") if draft else None
    if not existing:
        db.add(row)
    db.flush()
    lines = []
    if data.kind in {"expense", "income"}:
        category = internal_account(
            db, data.book_id, data.kind, data.kind + ":" + data.category, data.currency
        )
        signed = -amount if data.kind == "expense" else amount
        lines = [(account, signed), (category, -signed)]
    elif data.kind == "adjustment":
        category = internal_account(db, data.book_id, "equity", "余额调整", data.currency)
        lines = [(account, amount), (category, -amount)]
    elif data.kind == "transfer":
        target = get_account(db, data.book_id, data.counter_account_id)
        if target.id == account.id:
            raise Problem("same_account", "转出和转入账户不能相同")
        if target.currency == account.currency:
            if data.target_amount and money(data.target_amount, target.currency) != amount:
                raise Problem("invalid_transfer", "同币种转账金额必须相等")
            lines = [(account, -amount), (target, amount)]
        else:
            target_amount = money(data.target_amount, target.currency)
            bridge_from = internal_account(db, data.book_id, "exchange", "币种兑换", account.currency)
            bridge_to = internal_account(db, data.book_id, "exchange", "币种兑换", target.currency)
            lines = [
                (account, -amount),
                (bridge_from, amount),
                (target, target_amount),
                (bridge_to, -target_amount),
            ]
        if fee:
            expense = internal_account(db, data.book_id, "expense", "expense:手续费", data.currency)
            lines.extend([(account, -fee), (expense, fee)])
    elif data.kind == "refund":
        original = get_transaction(db, actor, data.original_id, "finance:write", lock=True)
        if original.salary_id:
            raise Problem("salary_batch", "请从工资单整单冲销，不能单独退款", 409)
        if (
            original.book_id != data.book_id
            or original.kind != "expense"
            or original.status != "posted"
            or original.currency != data.currency
        ):
            raise Problem("invalid_refund", "退款必须关联同账本、同币种的有效支出")
        refunded = db.scalar(
            select(func.coalesce(func.sum(LedgerTransaction.amount), 0)).where(
                LedgerTransaction.original_id == original.id,
                LedgerTransaction.kind == "refund",
                LedgerTransaction.status == "posted",
                LedgerTransaction.id != row.id,
            )
        )
        if refunded + amount > original.amount:
            raise Problem("refund_exceeds_original", "累计退款超过原支出")
        row.category = original.category
        category = internal_account(
            db, data.book_id, "expense", "expense:" + original.category, data.currency
        )
        lines = [(account, amount), (category, -amount)]
    if not draft:
        make_postings(db, row, lines)
        db.add(Outbox(kind="transaction", object_id=row.id, version=row.version))
    audit(db, actor, "finance.draft" if draft else "finance.posted", row.id, version=row.version)
    return transaction_dict(row)


@action(
    "finance_create_entry",
    Entry,
    "finance:write",
    write=True,
    description="原子记账，金额字符串，分录按币种平衡，转账不计重复消费",
)
def create_entry(db, actor, data):
    return build_entry(db, actor, data)


@action(
    "finance_prepare_entry",
    candidates.Candidate,
    "finance:write",
    write=True,
    description="保存待核对草稿，不计入账户余额",
)
def prepare_entry(db, actor, data):
    return candidates.prepare(db, actor, data)


@action("finance_commit_draft", Commit, "finance:write", write=True, description="按版本提交核对后的草稿")
def commit_draft(db, actor, data):
    candidate = candidates.get(db, actor, data.transaction_id, lock=True)
    if candidate:
        raise Problem(
            "incomplete_candidate",
            "请先编辑并补齐候选记录的必要字段",
            409,
            missing_fields=candidates.missing(candidate.data),
        )
    row = get_transaction(db, actor, data.transaction_id, "finance:write")
    db.scalar(select(Book).where(Book.id == row.book_id).with_for_update())
    db.refresh(row, with_for_update=True)
    expected(row, data.expected_version)
    if row.status != "draft":
        raise Problem("not_draft", "该交易不是草稿", 409)
    row.version += 1
    return build_entry(db, actor, Entry.model_validate(row.draft_data), existing=row)


@action(
    "finance_reverse_entry",
    Reverse,
    "finance:write",
    write=True,
    description="冲销正式交易并保留原记录及原因",
)
def reverse_entry(db, actor, data, *, salary_id=None):
    original = get_transaction(db, actor, data.transaction_id, "finance:write")
    db.scalar(select(Book).where(Book.id == original.book_id).with_for_update())
    db.refresh(original, with_for_update=True)
    expected(original, data.expected_version)
    if original.salary_id and original.salary_id != salary_id:
        raise Problem("salary_batch", "请从工资单整单冲销，确保实发与社保账户同步更新", 409)
    if original.status != "posted" or original.kind == "reversal":
        raise Problem("cannot_reverse", "该交易不能再次冲销", 409)
    if db.scalar(
        select(LedgerTransaction.id)
        .where(
            LedgerTransaction.original_id == original.id,
            LedgerTransaction.kind == "refund",
            LedgerTransaction.status == "posted",
        )
        .limit(1)
    ):
        raise Problem("has_refunds", "请先冲销相关退款，再冲销原支出", 409)
    row = LedgerTransaction(
        book_id=original.book_id,
        salary_id=original.salary_id,
        business_date=data.business_date,
        kind="reversal",
        account_id=original.account_id,
        counter_account_id=original.counter_account_id,
        amount=original.amount,
        currency=original.currency,
        category=original.category,
        project=original.project,
        original_id=original.id,
        merchant=original.merchant,
        note=data.reason,
        created_by=actor.id,
    )
    db.add(row)
    db.flush()
    postings = db.scalars(select(Posting).where(Posting.transaction_id == original.id)).all()
    make_postings(db, row, [(db.get(Account, p.account_id), -p.amount) for p in postings])
    original.status, original.version = "reversed", original.version + 1
    db.add(Outbox(kind="transaction", object_id=original.id, version=original.version))
    db.add(Outbox(kind="transaction", object_id=row.id, version=row.version))
    audit(db, actor, "finance.reversed", original.id, reversal_id=row.id)
    return transaction_dict(row)


def filtered(actor, data):
    query = scope_query(
        select(LedgerTransaction)
        .join(Book)
        .where(Book.owner_id == actor.user_id, LedgerTransaction.status != "discarded"),
        Book.id,
        actor,
        "finance:read",
    )
    for key in ["book_id", "currency", "category", "project", "status"]:
        if getattr(data, key):
            query = query.where(getattr(LedgerTransaction, key) == getattr(data, key))
    if data.account_id:
        query = query.where(
            LedgerTransaction.id.in_(
                select(Posting.transaction_id).where(Posting.account_id == data.account_id)
            )
        )
    if data.start_date:
        query = query.where(LedgerTransaction.business_date >= data.start_date)
    if data.end_date:
        query = query.where(LedgerTransaction.business_date < data.end_date)
    if data.query:
        query = query.where(
            LedgerTransaction.merchant.contains(data.query, autoescape=True)
            | LedgerTransaction.note.contains(data.query, autoescape=True)
        )
    return query


@action(
    "finance_list_transactions",
    FinanceFilter,
    "finance:read",
    description="按完整结构化条件查询交易；结束日期不包含",
)
def list_transactions(db, actor, data):
    query = filtered(actor, data)
    candidate_query = candidates.filtered(actor, data)
    candidate_count = db.scalar(select(func.count()).select_from(candidate_query.subquery()))
    total = db.scalar(select(func.count()).select_from(query.subquery())) + candidate_count
    from .models import LedgerCandidate

    pending = (
        [
            candidates.view(x)
            for x in db.scalars(
                candidate_query.order_by(LedgerCandidate.created_at.desc(), LedgerCandidate.id)
                .offset(data.offset)
                .limit(data.limit)
            )
        ]
        if data.offset < candidate_count
        else []
    )
    regular = [
        transaction_dict(x)
        for x in db.scalars(
            query.order_by(
                LedgerTransaction.business_date.desc(),
                LedgerTransaction.created_at.desc(),
                LedgerTransaction.id,
            )
            .offset(max(0, data.offset - candidate_count))
            .limit(data.limit - len(pending))
        )
    ]
    return {"items": pending + regular, "total": total}


@action("finance_get_transaction", TransactionID, "finance:read", description="读取权威交易、复式分录与来源")
def transaction_detail(db, actor, data):
    candidate = candidates.get(db, actor, data.transaction_id, "finance:read")
    if candidate:
        return candidates.view(candidate)
    from .links import attachments

    row = get_transaction(db, actor, data.transaction_id)
    postings = db.execute(
        select(Posting, Account).join(Account).where(Posting.transaction_id == row.id)
    ).all()
    automation = None
    if actor.kind == "human" and row.automation_run_id:
        run = db.get(ScheduleRun, row.automation_run_id)
        schedule = db.get(CalendarSchedule, run.schedule_id)
        if schedule.owner_id == actor.user_id:
            automation = {
                "schedule_id": schedule.id,
            }
    return {
        **transaction_dict(row),
        "automation": automation,
        "attachments": attachments(db, actor, row.id),
        "draft_data": row.draft_data if row.status == "draft" else None,
        "postings": [
            {
                "account_id": a.id,
                "account_name": a.name,
                "kind": a.kind,
                "currency": p.currency,
                "amount": formatted(p.amount, p.currency),
            }
            for p, a in postings
        ],
    }


@action(
    "finance_summarize",
    FinanceFilter,
    "finance:read",
    description="完整 SQL 精确收支汇总；按币种独立、退款按发生日冲减、转账本金不计支出",
)
def summarize(db, actor, data):
    ids = (
        filtered(actor, data)
        .where(LedgerTransaction.status.in_(["posted", "reversed"]))
        .with_only_columns(LedgerTransaction.id)
    )
    rows = db.execute(
        select(Posting.currency, Account.kind, Account.name, func.sum(Posting.amount))
        .join(Account)
        .where(Posting.transaction_id.in_(ids), Account.kind.in_(["expense", "income"]))
        .group_by(Posting.currency, Account.kind, Account.name)
    ).all()
    totals = {}
    categories = []
    for currency, kind, name, value in rows:
        group = totals.setdefault(currency, {"income": Decimal(0), "expense": Decimal(0)})
        amount = value if kind == "expense" else -value
        group[kind] += amount
        categories.append(
            {
                "currency": currency,
                "kind": kind,
                "category": name.partition(":")[2] or name,
                "amount": formatted(amount, currency),
            }
        )
    month_expression = func.to_char(LedgerTransaction.business_date, "YYYY-MM")
    months = db.execute(
        select(month_expression, Posting.currency, Account.kind, func.sum(Posting.amount))
        .join(Posting, Posting.transaction_id == LedgerTransaction.id)
        .join(Account, Posting.account_id == Account.id)
        .where(LedgerTransaction.id.in_(ids), Account.kind.in_(["expense", "income"]))
        .group_by(month_expression, Posting.currency, Account.kind)
    ).all()
    return {
        "totals": [
            {
                "currency": c,
                "income": formatted(x["income"], c),
                "expense": formatted(x["expense"], c),
                "net": formatted(x["income"] - x["expense"], c),
            }
            for c, x in totals.items()
        ],
        "categories": categories,
        "months": [
            {
                "month": month,
                "currency": c,
                "kind": kind,
                "amount": formatted(v if kind == "expense" else -v, c),
            }
            for month, c, kind, v in months
        ],
        "record_count": db.scalar(select(func.count()).select_from(ids.subquery())),
        "draft_count": db.scalar(
            select(func.count()).select_from(
                filtered(actor, data.model_copy(update={"status": "draft"})).subquery()
            )
        )
        + db.scalar(
            select(func.count()).select_from(
                candidates.filtered(actor, data.model_copy(update={"status": "draft"})).subquery()
            )
        ),
        "start_date": str(data.start_date) if data.start_date else None,
        "end_date_exclusive": str(data.end_date) if data.end_date else None,
        "basis": "业务日期；退款按发生日冲减，转账/信用卡还款本金不重复计入支出；币种分开",
    }


class EditDraft(Entry):
    transaction_id: str
    expected_version: int = Field(ge=1)


@action("finance_update_draft", EditDraft, "finance:write", write=True, mcp=False)
def update_draft(db, actor, data):
    candidate = candidates.get(db, actor, data.transaction_id, lock=True)
    if candidate:
        return candidates.complete(db, actor, candidate, data, draft=True)
    row = get_transaction(db, actor, data.transaction_id, "finance:write")
    db.scalar(select(Book).where(Book.id == row.book_id).with_for_update())
    db.refresh(row, with_for_update=True)
    expected(row, data.expected_version)
    if row.status != "draft" or row.book_id != data.book_id:
        raise Problem("not_draft", "只能编辑本账本中的草稿", 409)
    entry = Entry.model_validate(data.model_dump(exclude={"transaction_id", "expected_version"}))
    for key, value in entry.model_dump(exclude={"target_amount", "fee"}).items():
        setattr(row, key, value)
    row.version += 1
    return build_entry(db, actor, entry, draft=True, existing=row)


@action("finance_discard_draft", Commit, "finance:write", write=True, mcp=False)
def discard_draft(db, actor, data):
    candidate = candidates.get(db, actor, data.transaction_id, lock=True)
    if candidate:
        expected(candidate, data.expected_version)
        candidate.state, candidate.version = "discarded", candidate.version + 1
        audit(db, actor, "finance.candidate_discarded", candidate.id)
        return {"id": candidate.id, "discarded": True}
    row = get_transaction(db, actor, data.transaction_id, "finance:write", lock=True)
    expected(row, data.expected_version)
    if row.status != "draft":
        raise Problem("not_draft", "只能删除未记账草稿", 409)
    row.status, row.version = "discarded", row.version + 1
    audit(db, actor, "finance.draft_discarded", row.id)
    return {"id": row.id, "version": row.version, "discarded": True}
