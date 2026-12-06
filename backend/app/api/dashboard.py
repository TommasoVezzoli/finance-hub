from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services import networth, reports

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary")
def get_summary(db: Session = Depends(get_db)):
    return networth.summary(db)


@router.get("/networth-history")
def get_networth_history(days: int = Query(365, le=3650), db: Session = Depends(get_db)):
    return networth.history(db, days=days)


@router.get("/spending")
def spending_by_category(month: str, db: Session = Depends(get_db)):
    """Expense totals per category for a month (YYYY-MM), excluding internal transfers."""
    return reports.spending_by_category(db, month)


@router.get("/monthly")
def monthly_cashflow(months: int = Query(12, le=60), db: Session = Depends(get_db)):
    """Income vs expenses per month, excluding internal transfers."""
    return reports.monthly_cashflow(db, months)
