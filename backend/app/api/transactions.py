from datetime import date
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    CategoryOut,
    ManualTransactionIn,
    RuleIn,
    RuleOut,
    TransactionOut,
    TransactionPage,
    TransactionUpdate,
)
from app.db.models import Category, CategoryRule, Transaction, TransactionSource
from app.db.session import get_db
from app.services.categorize import apply_rule_retroactively
from app.services.ingest import NormalizedTransaction, compute_dedup_hash
from app.services.reports import counts_in_analytics
from app.services.transfers import set_transfer_by_user

router = APIRouter(prefix="/api", tags=["transactions"])


@router.get("/transactions", response_model=TransactionPage)
def list_transactions(
    account_id: int | None = None,
    category_id: int | None = None,
    uncategorized: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    search: str | None = None,
    include_transfers: bool = True,
    not_counted: bool = False,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    query = select(Transaction)
    if account_id is not None:
        query = query.where(Transaction.account_id == account_id)
    if category_id is not None:
        query = query.where(Transaction.category_id == category_id)
    if uncategorized:
        query = query.where(Transaction.category_id.is_(None))
    if date_from:
        query = query.where(Transaction.booking_date >= date_from)
    if date_to:
        query = query.where(Transaction.booking_date <= date_to)
    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(Transaction.description.ilike(pattern), Transaction.counterparty.ilike(pattern))
        )
    if not include_transfers:
        query = query.where(Transaction.is_internal_transfer.is_(False))

    if not_counted:
        query = query.where(~counts_in_analytics())

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(
        query.order_by(Transaction.booking_date.desc(), Transaction.id.desc())
        .limit(min(limit, 200))
        .offset(offset)
    ).all()
    return TransactionPage(items=items, total=total or 0)


@router.post("/transactions", response_model=TransactionOut, status_code=201)
def create_manual_transaction(payload: ManualTransactionIn, db: Session = Depends(get_db)):
    # Manual entries are never deduplicated against imports: give them a unique hash.
    normalized = NormalizedTransaction(
        booking_date=payload.booking_date,
        amount=payload.amount,
        currency="EUR",
        description=payload.description,
        counterparty=payload.counterparty,
        external_id=f"manual-{uuid4().hex}",
    )
    tx = Transaction(
        account_id=payload.account_id,
        booking_date=payload.booking_date,
        amount=payload.amount,
        currency="EUR",
        description=payload.description,
        counterparty=payload.counterparty,
        category_id=payload.category_id,
        source=TransactionSource.manual,
        external_id=normalized.external_id,
        dedup_hash=compute_dedup_hash(payload.account_id, normalized, occurrence=1),
    )
    db.add(tx)
    db.commit()
    return tx


@router.patch("/transactions/{tx_id}", response_model=TransactionOut)
def update_transaction(tx_id: int, payload: TransactionUpdate, db: Session = Depends(get_db)):
    tx = db.get(Transaction, tx_id)
    if tx is None:
        raise HTTPException(404, "Transaction not found")
    data = payload.model_dump(exclude_unset=True)
    if "is_internal_transfer" in data:
        set_transfer_by_user(db, tx, data.pop("is_internal_transfer"))
    for key, value in data.items():
        setattr(tx, key, value)
    db.commit()
    return tx


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db)):
    return db.scalars(select(Category).order_by(Category.kind, Category.name)).all()


@router.get("/rules", response_model=list[RuleOut])
def list_rules(db: Session = Depends(get_db)):
    return db.scalars(select(CategoryRule).order_by(CategoryRule.priority, CategoryRule.id)).all()


@router.post("/rules", response_model=RuleOut, status_code=201)
def create_rule(payload: RuleIn, db: Session = Depends(get_db)):
    if db.get(Category, payload.category_id) is None:
        raise HTTPException(404, "Category not found")
    rule = CategoryRule(
        category_id=payload.category_id,
        pattern=payload.pattern,
        match_type=payload.match_type,
        priority=payload.priority,
        outgoing_only=payload.outgoing_only,
    )
    db.add(rule)
    db.commit()
    if payload.apply_to_existing:
        apply_rule_retroactively(db, rule)
    return rule


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    rule = db.get(CategoryRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Rule not found")
    db.delete(rule)
    db.commit()
