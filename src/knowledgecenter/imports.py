"""Explicit preview/commit import; exact source IDs never deduplicate real same-value payments."""

import csv
import hashlib
import io
from pathlib import PurePath

from fastapi import APIRouter, File, Request, UploadFile
from pydantic import Field, ValidationError
from sqlalchemy import select

from .actions import Input, action
from .common import Problem, audit
from .db import transaction
from .ledger import Entry, build_entry, get_account, get_book, money
from .models import Book, ImportBatch, LedgerTransaction, SourceRecord

router = APIRouter(prefix="/api/v1/finance")


@router.post("/import/read")
async def read_file(request: Request, file: UploadFile = File(...)):
    from .app import actor_for

    with transaction() as db:
        actor_for(db, request, write=True)
    content = await file.read(5 * 1024 * 1024 + 1)
    await file.close()
    if len(content) > 5 * 1024 * 1024:
        raise Problem("file_too_large", "导入文件最大 5 MiB", 413)
    extension = PurePath(file.filename or "").suffix.lower()
    try:
        if extension == ".csv":
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = content.decode("gb18030")
            rows = list(csv.reader(io.StringIO(text)))
        elif extension == ".xlsx":
            import zipfile

            from openpyxl import load_workbook

            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if sum(x.file_size for x in archive.infolist()) > 30 * 1024 * 1024:
                    raise Problem("expanded_file_too_large", "表格解压后过大")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                rows = []
                for row in workbook.active.iter_rows(values_only=True):
                    rows.append([str(x) if x is not None else "" for x in row])
                    if len(rows) > 1001:
                        break
            finally:
                workbook.close()
        else:
            raise Problem("unsupported_file", "账单导入仅支持 CSV / XLSX")
    except Problem:
        raise
    except Exception:
        raise Problem("invalid_import_file", "无法读取文件，请使用 UTF-8 CSV 或有效 XLSX") from None
    if not rows or len(rows) > 1001 or len(rows[0]) > 100:
        raise Problem("import_row_limit", "每批支持 1–1000 行及最多 100 列")
    return {
        "filename": PurePath(file.filename).name[:240],
        "file_hash": hashlib.sha256(content).hexdigest(),
        "headers": rows[0],
        "rows": [r for r in rows[1:] if any(r)],
    }


class ImportRow(Input):
    source_id: str = Field(default="", max_length=160)
    entry: dict


class Preview(Input):
    book_id: str
    source_name: str = Field(min_length=1, max_length=80)
    filename: str = Field(max_length=240)
    file_hash: str = Field(pattern="^[a-f0-9]{64}$")
    rows: list[ImportRow] = Field(min_length=1, max_length=1000)


def examine(db, actor, row, book_id):
    try:
        data = Entry.model_validate(row["entry"])
        if data.book_id != book_id:
            raise Problem("book_mismatch", "账本不匹配")
        money(data.amount, data.currency)
        account = get_account(db, book_id, data.account_id)
        if account.currency != data.currency:
            raise Problem("currency_mismatch", "账户币种不匹配")
        if data.kind not in {"expense", "income"}:
            raise Problem("import_kind", "批量导入支持收入/支出，转账及退款请核对后单独录入")
        if db.scalar(
            select(SourceRecord.id).where(
                SourceRecord.book_id == book_id, SourceRecord.source_key == row["source_key"]
            )
        ):
            return "duplicate", "该来源流水已导入"
        existing = db.scalar(
            select(LedgerTransaction.id)
            .where(
                LedgerTransaction.book_id == book_id,
                LedgerTransaction.business_date == data.business_date,
                LedgerTransaction.amount == money(data.amount, data.currency),
                LedgerTransaction.currency == data.currency,
                LedgerTransaction.kind == data.kind,
                LedgerTransaction.account_id == data.account_id,
                LedgerTransaction.merchant == data.merchant,
                LedgerTransaction.status == "posted",
            )
            .limit(1)
        )
        return (
            ("review", "存在同日同额同账户交易，确认是独立流水后才导入") if existing else ("ready", "可导入")
        )
    except ValidationError as error:
        labels = {
            "kind": "交易类型",
            "business_date": "日期",
            "amount": "金额",
            "currency": "币种",
            "account_id": "资金账户",
            "book_id": "账本",
        }
        fields = [labels.get(str(e["loc"][0]), "导入内容") for e in error.errors()]
        return "error", "请核对：" + "、".join(dict.fromkeys(fields))
    except Problem as error:
        return "error", error.message


@action("finance_preview_import", Preview, "finance:write", write=True, mcp=False)
def preview(db, actor, data):
    get_book(db, actor, data.book_id, "finance:write")
    rows = []
    seen = set()
    for index, source in enumerate(data.rows):
        key = (
            ("id:" + data.source_name + ":" + source.source_id)
            if source.source_id
            else ("file:" + data.file_hash + ":" + str(index))
        )
        row = {"index": index, "source_key": key, "entry": source.entry}
        row["status"], row["message"] = examine(db, actor, row, data.book_id)
        if key in seen:
            row["status"], row["message"] = "duplicate", "本批次中重复的来源流水号"
        seen.add(key)
        rows.append(row)
    batch = ImportBatch(book_id=data.book_id, file_hash=data.file_hash, filename=data.filename, rows=rows)
    db.add(batch)
    db.flush()
    audit(db, actor, "finance.import_preview", batch.id, count=len(rows))
    return {"batch_id": batch.id, "rows": rows}


class CommitRow(Input):
    index: int = Field(ge=0)
    entry: dict
    confirm_possible_duplicate: bool = False


class CommitImport(Input):
    batch_id: str
    rows: list[CommitRow] = Field(min_length=1, max_length=1000)


@action("finance_commit_import", CommitImport, "finance:write", write=True, mcp=False)
def commit(db, actor, data):
    batch = db.get(ImportBatch, data.batch_id)
    if not batch:
        raise Problem("not_found", "导入批次不存在", 404)
    get_book(db, actor, batch.book_id, "finance:write")
    db.scalar(select(Book).where(Book.id == batch.book_id).with_for_update())
    db.refresh(batch)
    if batch.state != "preview":
        raise Problem("import_closed", "批次已经提交", 409)
    by_index = {row["index"]: row for row in batch.rows}
    seen, posted, skipped = set(), [], 0
    for candidate in data.rows:
        if candidate.index not in by_index or candidate.index in seen:
            raise Problem("invalid_import_rows", "批次行选择无效")
        seen.add(candidate.index)
        row = {**by_index[candidate.index], "entry": candidate.entry}
        state, message = examine(db, actor, row, batch.book_id)
        if state == "duplicate":
            skipped += 1
            continue
        if state == "error" or state == "review" and not candidate.confirm_possible_duplicate:
            raise Problem("import_needs_review", f"第 {candidate.index + 1} 行：{message}", 409)
        entry = build_entry(db, actor, Entry.model_validate(candidate.entry))
        db.add(
            SourceRecord(
                book_id=batch.book_id,
                batch_id=batch.id,
                source_key=row["source_key"],
                transaction_id=entry["id"],
            )
        )
        db.flush()
        posted.append(entry["id"])
    batch.state = "committed"
    audit(db, actor, "finance.import_committed", batch.id, count=len(posted), skipped=skipped)
    return {"batch_id": batch.id, "created": len(posted), "skipped": skipped, "transaction_ids": posted}


@router.get("/export")
def export(request: Request, params: str = "{}"):
    import json

    from fastapi.responses import Response

    from . import candidates
    from .app import actor_for
    from .ledger import FinanceFilter, filtered, transaction_dict

    try:
        data = FinanceFilter.model_validate(json.loads(params))
    except (ValueError, ValidationError):
        raise Problem("invalid_input", "筛选条件不正确", 422) from None
    output = io.StringIO()
    writer = csv.writer(output)
    columns = [
        "id",
        "business_date",
        "kind",
        "status",
        "currency",
        "amount",
        "merchant",
        "category",
        "project",
        "note",
    ]
    writer.writerow(columns)
    with transaction() as db:
        actor = actor_for(db, request)
        rows = db.scalars(
            filtered(actor, data)
            .order_by(LedgerTransaction.business_date, LedgerTransaction.id)
            .limit(100001)
        ).all()
        if len(rows) > 100000:
            raise Problem("export_limit", "请按日期分段导出，每次最多 100000 条")
        for row in rows:
            values = transaction_dict(row)
            writer.writerow(
                [
                    ("'" + str(values[k]))
                    if str(values[k]).startswith(("=", "+", "-", "@", "\t", "\r"))
                    else str(values[k])
                    for k in columns
                ]
            )
        pending = db.scalars(candidates.filtered(actor, data).limit(100001 - len(rows))).all()
        if len(rows) + len(pending) > 100000:
            raise Problem("export_limit", "请按日期分段导出，每次最多 100000 条")
        for row in pending:
            values = candidates.view(row)
            writer.writerow(
                [
                    ("'" + str(values.get(k)))
                    if str(values.get(k) or "").startswith(("=", "+", "-", "@", "\t", "\r"))
                    else str(values.get(k) or "")
                    for k in columns
                ]
            )
        audit(db, actor, "finance.export", data.book_id, count=len(rows) + len(pending))
    return Response(
        "\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="knowledgecenter-transactions.csv"'},
    )
