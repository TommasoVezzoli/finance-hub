"""Spending and cashflow aggregations, shared by the dashboard API and the AI advisor."""

from datetime import date

from sqlalchemy import ColumnElement, and_, extract, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Category, CategoryKind, Transaction


def counts_in_analytics() -> ColumnElement[bool]:
    """Real income and spending: no money moved between own accounts (flagged, or in a
    transfer category such as Investments) and nothing the user excluded."""
    transfer_categories = select(Category.id).where(Category.kind == CategoryKind.transfer)
    return and_(
        Transaction.is_internal_transfer.is_(False),
        Transaction.excluded_from_analytics.is_(False),
        or_(
            Transaction.category_id.is_(None),
            Transaction.category_id.not_in(transfer_categories),
        ),
    )


def _month_bounds(month: str) -> tuple[date, date]:
    year, mon = (int(p) for p in month.split("-"))
    start = date(year, mon, 1)
    end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    return start, end


def spending_by_category(db: Session, month: str) -> list[dict]:
    """Expense totals per category for a month (YYYY-MM). See counts_in_analytics()."""
    start, end = _month_bounds(month)
    rows = db.execute(
        select(
            Category.id,
            Category.name,
            Category.icon,
            func.sum(Transaction.amount).label("total"),
            func.count(Transaction.id).label("count"),
        )
        .join(Category, Category.id == Transaction.category_id, isouter=True)
        .where(
            Transaction.amount < 0,
            counts_in_analytics(),
            Transaction.booking_date >= start,
            Transaction.booking_date < end,
        )
        .group_by(Category.id)
        .order_by(func.sum(Transaction.amount))
    ).all()
    out = []
    for cat_id, name, icon, total, count in rows:
        out.append(
            {
                "category_id": cat_id,
                "category": name or "Uncategorized",
                "icon": icon or "❔",
                "total": float(abs(total)),
                "count": count,
            }
        )
    return out


def monthly_cashflow(db: Session, months: int = 12) -> list[dict]:
    """Income vs expenses per month. See counts_in_analytics()."""
    rows = db.execute(
        select(
            extract("year", Transaction.booking_date).label("y"),
            extract("month", Transaction.booking_date).label("m"),
            func.sum(func.max(Transaction.amount, 0)).label("income"),
            func.sum(func.min(Transaction.amount, 0)).label("expenses"),
        )
        .where(counts_in_analytics())
        .group_by("y", "m")
        .order_by("y", "m")
    ).all()
    series = [
        {
            "month": f"{int(y):04d}-{int(m):02d}",
            "income": float(income or 0),
            "expenses": float(abs(expenses or 0)),
        }
        for y, m, income, expenses in rows
    ]
    return series[-months:]
