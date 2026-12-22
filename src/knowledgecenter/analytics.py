"""Exact, currency-separated ledger statistics for the web dashboard."""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from pydantic import model_validator
from sqlalchemy import Numeric, case, cast, func, select

from .actions import Input, action
from .common import fields, scope_query
from .ledger import CURRENCIES, formatted, get_book
from .models import Account, Book, Posting, Salary, SalaryContribution
from .models import LedgerTransaction as Tx

ZERO = Decimal(0)


class StatisticsRange(Input):
    book_id: str | None = None
    currency: str = "CNY"
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def valid_range(self):
        if not 0 < (self.end_date - self.start_date).days <= 366:
            raise ValueError("请选择 1–366 天，结束日期不含当天")
        if self.start_date.year < 1900 or self.currency not in CURRENCIES:
            raise ValueError("请选择 1900 年以后的日期和支持的币种")
        return self


def total(column, condition=True):
    return func.coalesce(func.sum(case((condition, column), else_=0)), 0)


@action("finance_statistics", StatisticsRange, "finance:read", mcp=False)
def statistics(db, actor, data):
    actor.human()
    if data.book_id:
        get_book(db, actor, data.book_id)
    books = scope_query(select(Book.id).where(Book.owner_id == actor.user_id), Book.id, actor, "finance:read")
    if data.book_id:
        books = books.where(Book.id == data.book_id)
    start, end = data.start_date, data.end_date
    days = (end - start).days
    previous_start = start - timedelta(days=days)
    c = data.currency

    # Aggregate the complete matching posting set. Never use the paginated transaction list.
    lines = (
        select(
            Tx.id.label("transaction_id"),
            Tx.business_date.label("day"),
            Tx.merchant,
            Account.kind,
            Account.name,
            Posting.amount,
        )
        .select_from(Tx)
        .join(Posting, Posting.transaction_id == Tx.id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Tx.book_id.in_(books),
            Account.book_id == Tx.book_id,
            Tx.status.in_(["posted", "reversed"]),
            Posting.currency == c,
            Tx.business_date >= previous_start,
            Tx.business_date < end,
        )
        .subquery()
    )
    day_rows = (
        db.execute(
            select(
                lines.c.day,
                total(-lines.c.amount, lines.c.kind == "income").label("income"),
                total(lines.c.amount, lines.c.kind == "expense").label("expense"),
                total(lines.c.amount, (lines.c.kind == "expense") & (lines.c.amount > 0)).label("spending"),
                total(-lines.c.amount, (lines.c.kind == "expense") & (lines.c.amount < 0)).label("credits"),
                total(lines.c.amount, lines.c.kind.in_(["asset", "liability"])).label("asset_change"),
                func.count(func.distinct(lines.c.transaction_id))
                .filter(lines.c.kind.in_(["income", "expense"]))
                .label("count"),
            ).group_by(lines.c.day)
        )
        .mappings()
        .all()
    )
    by_day = {r["day"]: r for r in day_rows}
    sum_keys = ("income", "expense", "spending", "credits")

    def period_totals(lower, upper):
        result = {k: sum((r[k] for r in day_rows if lower <= r["day"] < upper), ZERO) for k in sum_keys}
        result["net"] = result["income"] - result["expense"]
        return result

    current = period_totals(start, end)
    previous = period_totals(previous_start, start)

    # Account balances include opening entries, transfers and all historical corrections.
    balances = (
        select(Posting.account_id, func.sum(Posting.amount).label("balance"))
        .join(Tx, Tx.id == Posting.transaction_id)
        .where(
            Tx.book_id.in_(books),
            Tx.status.in_(["posted", "reversed"]),
            Posting.currency == c,
            Tx.business_date < end,
        )
        .group_by(Posting.account_id)
        .subquery()
    )
    accounts = []
    assets, liabilities, benefit_balance = ZERO, ZERO, ZERO
    for account, signed in db.execute(
        select(Account, func.coalesce(balances.c.balance, 0))
        .outerjoin(balances, balances.c.account_id == Account.id)
        .where(Account.book_id.in_(books), Account.currency == c, Account.kind.in_(["asset", "liability"]))
        .order_by(Account.kind, Account.name, Account.id)
    ):
        balance = -signed if account.kind == "liability" else signed
        if account.kind == "asset":
            assets += balance
            if account.benefit_kind:
                benefit_balance += balance
        else:
            liabilities += balance
        accounts.append(
            fields(account, "id", "name", "book_id", "kind", "benefit_kind", "archived")
            | {"balance": formatted(balance, c)}
        )
    net_worth = assets - liabilities
    opening_net_worth = net_worth - sum(
        (r["asset_change"] for r in day_rows if start <= r["day"] < end), ZERO
    )
    running = opening_net_worth
    daily, monthly = [], {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        r = by_day.get(day, {})
        values = {k: r.get(k, ZERO) for k in sum_keys}
        values["net"] = values["income"] - values["expense"]
        running += r.get("asset_change", ZERO)
        daily.append(
            {
                "date": str(day),
                **{k: formatted(v, c) for k, v in values.items()},
                "net_worth": formatted(running, c),
                "count": r.get("count", 0),
            }
        )
        month = str(day)[:7]
        bucket = monthly.setdefault(month, {k: ZERO for k in (*sum_keys, "net")})
        for k, value in values.items():
            bucket[k] += value
        bucket["net_worth"] = running

    categories = []
    for kind, name, value, positive, negative in db.execute(
        select(
            lines.c.kind,
            lines.c.name,
            func.sum(lines.c.amount),
            total(lines.c.amount, lines.c.amount > 0),
            total(-lines.c.amount, lines.c.amount < 0),
        )
        .where(lines.c.day >= start, lines.c.kind.in_(["expense", "income"]))
        .group_by(lines.c.kind, lines.c.name)
    ):
        gross, credit = (positive, negative) if kind == "expense" else (negative, positive)
        categories.append(
            {
                "kind": kind,
                "name": name.partition(":")[2] or name,
                "amount": formatted(value if kind == "expense" else -value, c),
                "gross": formatted(gross, c),
                "credits": formatted(credit, c),
            }
        )
    categories.sort(key=lambda r: (-Decimal(r["gross"]), r["name"]))
    composition = {}
    for kind in ("income", "expense"):
        group = [r for r in categories if r["kind"] == kind and Decimal(r["gross"]) > 0]
        items = [{"name": r["name"], "amount": r["gross"]} for r in group[:5]]
        if len(group) > 5:
            items.append(
                {
                    "name": f"其他分类（{len(group) - 5} 项）",
                    "amount": formatted(sum((Decimal(r["gross"]) for r in group[5:]), ZERO), c),
                }
            )
        composition[kind] = {
            "items": items,
            "total": formatted(sum((Decimal(r["gross"]) for r in group), ZERO), c),
        }
    merchant = func.coalesce(func.nullif(func.trim(lines.c.merchant), ""), "未填写商家")
    merchants = [
        {"name": name, "amount": formatted(amount, c), "count": count}
        for name, amount, count in db.execute(
            select(merchant, func.sum(lines.c.amount), func.count(func.distinct(lines.c.transaction_id)))
            .where(lines.c.day >= start, lines.c.kind == "expense", lines.c.amount > 0)
            .group_by(merchant)
            .order_by(func.sum(lines.c.amount).desc(), merchant)
            .limit(8)
        )
    ]

    salary_filter = (
        Salary.book_id.in_(books),
        Salary.currency == c,
        Salary.pay_date >= start,
        Salary.pay_date < end,
    )
    salary_keys = (
        "gross_amount",
        "allowances",
        "deductions",
        "tax",
        "employee_amount",
        "employer_amount",
        "net_amount",
        "adjustment",
        "credited_amount",
        "ledger_income",
    )
    salary_row = (
        db.execute(
            select(
                func.count().label("count"),
                *(
                    func.coalesce(func.sum(cast(Salary.totals[k].astext, Numeric)), 0).label(k)
                    for k in salary_keys
                ),
            ).where(*salary_filter, Salary.state == "confirmed")
        )
        .mappings()
        .one()
    )
    contributions = [
        {
            "kind": kind,
            "employee": formatted(employee, c),
            "employer": formatted(employer, c),
            "credited": formatted(credited, c),
        }
        for kind, employee, employer, credited in db.execute(
            select(
                SalaryContribution.kind,
                func.sum(SalaryContribution.employee_amount),
                func.sum(SalaryContribution.employer_amount),
                func.sum(SalaryContribution.employee_credit + SalaryContribution.employer_credit),
            )
            .join(Salary, Salary.id == SalaryContribution.salary_id)
            .where(*salary_filter, Salary.state == "confirmed", SalaryContribution.currency == c)
            .group_by(SalaryContribution.kind)
            .order_by(SalaryContribution.kind)
        )
    ]
    saving_rate = (
        (current["net"] / current["income"] * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)
        if current["income"] > 0
        else None
    )
    return {
        "book_id": data.book_id,
        "currency": c,
        "start_date": str(start),
        "end_date_exclusive": str(end),
        "days": days,
        "previous_start_date": str(previous_start),
        "previous_end_date_exclusive": str(start),
        "totals": {k: formatted(v, c) for k, v in current.items()},
        "previous": {k: formatted(v, c) for k, v in previous.items()},
        "saving_rate": str(saving_rate) if saving_rate is not None else None,
        "daily_average": formatted(
            (current["expense"] / days).quantize(Decimal(1).scaleb(-CURRENCIES[c]), ROUND_HALF_UP), c
        ),
        "record_count": sum(r["count"] for r in daily),
        "active_days": sum(1 for r in daily if Decimal(r["spending"]) > 0),
        "assets": {
            "total": formatted(assets, c),
            "liabilities": formatted(liabilities, c),
            "net_worth": formatted(net_worth, c),
            "opening_net_worth": formatted(opening_net_worth, c),
            "benefits": formatted(benefit_balance, c),
        },
        "accounts": accounts,
        "daily": daily,
        "monthly": [
            {"date": month, **{k: formatted(v, c) for k, v in values.items()}}
            for month, values in monthly.items()
        ],
        "categories": categories,
        "composition": composition,
        "merchants": merchants,
        "salary": {
            "count": salary_row["count"],
            **{k: formatted(salary_row[k], c) for k in salary_keys},
            "pending_count": db.scalar(
                select(func.count()).select_from(Salary).where(*salary_filter, Salary.state == "pending")
            ),
            "contributions": contributions,
        },
    }
