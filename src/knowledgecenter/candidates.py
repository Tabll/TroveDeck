from datetime import date, datetime
from typing import Literal

from pydantic import Field
from sqlalchemy import select

from .actions import Input
from .common import Problem, audit, expected, fields, scope_query
from .models import Book, LedgerCandidate


class Candidate(Input):
    book_id: str
    business_date: date | None = None
    occurred_at: datetime | None = None
    kind: Literal["expense", "income", "transfer", "refund"] | None = None
    account_id: str | None = None
    amount: str | None = None
    currency: str | None = None
    counter_account_id: str | None = None
    target_amount: str | None = None
    fee: str = "0"
    category: str = Field(default="其他", min_length=1, max_length=120)
    merchant: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=10000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    project: str = Field(default="", max_length=120)
    original_id: str | None = None


def missing(data):
    required = ["business_date", "kind", "account_id", "amount", "currency"]
    if data.get("kind") == "transfer":
        required.append("counter_account_id")
    if data.get("kind") == "refund":
        required.append("original_id")
    return [key for key in required if not data.get(key)]


def view(row):
    return {
        **row.data,
        **fields(row, "id", "book_id", "version", "created_at", "created_by"),
        "status": "draft",
        "is_candidate": True,
        "missing_fields": missing(row.data),
        "draft_data": row.data,
        "postings": [],
        "attachments": [],
    }


def get(db, actor, candidate_id, permission="finance:write", lock=False):
    from .ledger import get_book

    row = db.scalar(
        select(LedgerCandidate).where(LedgerCandidate.id == candidate_id, LedgerCandidate.state == "draft")
    )
    if not row:
        return None
    get_book(db, actor, row.book_id, permission)
    if lock:
        db.scalar(select(Book).where(Book.id == row.book_id).with_for_update())
        db.refresh(row, with_for_update=True)
        if row.state != "draft":
            raise Problem("not_draft", "候选记录已处理", 409)
    return row


def prepare(db, actor, data):
    from .ledger import Entry, build_entry, get_book, money

    get_book(db, actor, data.book_id, "finance:write")
    payload = data.model_dump(mode="json")
    if data.amount and data.currency:
        money(data.amount, data.currency)
    if not missing(payload):
        return build_entry(db, actor, Entry.model_validate(payload), draft=True)
    row = LedgerCandidate(book_id=data.book_id, data=payload, created_by=actor.id)
    db.add(row)
    db.flush()
    audit(db, actor, "finance.candidate_created", row.id)
    return view(row)


def complete(db, actor, row, data, *, draft):
    from .ledger import build_entry

    expected(row, data.expected_version)
    if data.book_id != row.book_id:
        raise Problem("book_mismatch", "候选记录不能移到其他账本")
    entry = data.model_dump(exclude={"transaction_id", "expected_version"})
    from .ledger import Entry

    result = build_entry(db, actor, Entry.model_validate(entry), draft=draft)
    row.state, row.converted_id, row.version = "converted", result["id"], row.version + 1
    audit(db, actor, "finance.candidate_completed", row.id, transaction_id=result["id"])
    return result


def filtered(actor, data):
    query = scope_query(
        select(LedgerCandidate)
        .join(Book)
        .where(Book.owner_id == actor.user_id, LedgerCandidate.state == "draft"),
        Book.id,
        actor,
        "finance:read",
    )
    if data.status and data.status != "draft":
        query = query.where(False)
    if data.book_id:
        query = query.where(LedgerCandidate.book_id == data.book_id)
    for field in ["currency", "category", "project", "account_id"]:
        if getattr(data, field):
            query = query.where(LedgerCandidate.data[field].astext == getattr(data, field))
    if data.start_date:
        query = query.where(
            (LedgerCandidate.data["business_date"].astext >= str(data.start_date))
            | LedgerCandidate.data["business_date"].astext.is_(None)
        )
    if data.end_date:
        query = query.where(
            (LedgerCandidate.data["business_date"].astext < str(data.end_date))
            | LedgerCandidate.data["business_date"].astext.is_(None)
        )
    if data.query:
        query = query.where(
            LedgerCandidate.data["merchant"].astext.contains(data.query, autoescape=True)
            | LedgerCandidate.data["note"].astext.contains(data.query, autoescape=True)
        )
    return query
