"""Recognise money moved between your own accounts, which is neither income nor spending."""

import re
import unicodedata
from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CategoryKind, Transaction, TransactionSource

MAX_DAYS_APART = 3
_TITLES = {"herr", "frau", "mr", "mrs", "ms", "sig", "sigra", "dr", "dott"}


def _opposite_transactions(db: Session, tx: Transaction) -> list[Transaction]:
    """Same amount the other way on another account, closest date first."""
    window = timedelta(days=MAX_DAYS_APART)
    rows = db.scalars(
        select(Transaction).where(
            Transaction.account_id != tx.account_id,
            Transaction.amount == -tx.amount,
            Transaction.currency == tx.currency,
            Transaction.booking_date.between(tx.booking_date - window, tx.booking_date + window),
        )
    ).all()
    return sorted(rows, key=lambda row: (abs(row.booking_date - tx.booking_date), row.id))


def _could_be_transfer(tx: Transaction) -> bool:
    """A recognised shop or salary is not a transfer, even if an amount happens to match."""
    if tx.transfer_set_by_user or tx.is_internal_transfer or tx.amount == 0:
        return False
    return tx.category is None or tx.category.kind == CategoryKind.transfer


def _can_be_partner(db: Session, row: Transaction) -> bool:
    """Free to pair up: unflagged, or a known transfer still missing its other side (it was
    recognised by name or marked by hand before the other account was synced)."""
    if row.is_internal_transfer:
        return not any(other.is_internal_transfer for other in _opposite_transactions(db, row))
    return _could_be_transfer(row)


def detect_internal_transfers(db: Session, new_transactions: list[Transaction]) -> int:
    """Flag pairs of opposite amounts across own accounts within a few days."""
    count = 0
    for tx in new_transactions:
        if not _could_be_transfer(tx):
            continue
        match = next(
            (row for row in _opposite_transactions(db, tx) if _can_be_partner(db, row)), None
        )
        if match is not None:
            tx.is_internal_transfer = match.is_internal_transfer = True
            count += 2
    return count


def _name_parts(name: str | None) -> set[str]:
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return set(re.findall(r"[a-z]+", plain.lower())) - _TITLES


def flag_payments_to_self(db: Session, holder_names: Iterable[str]) -> int:
    """Flag payments sent to someone with the account holder's name, which also covers
    accounts that are not connected.

    Outgoing only: on incoming money some banks report the holder as the counterparty,
    and hiding a salary would be worse than missing a transfer.
    """
    holders = [parts for name in holder_names if len(parts := _name_parts(name)) >= 2]
    if not holders:
        return 0
    rows = db.scalars(
        select(Transaction).where(
            Transaction.amount < 0,
            Transaction.source == TransactionSource.api,
            Transaction.counterparty.is_not(None),
            Transaction.is_internal_transfer.is_(False),
            Transaction.transfer_set_by_user.is_(False),
        )
    ).all()
    count = 0
    for tx in rows:
        recipient = _name_parts(tx.counterparty)
        if len(recipient) >= 2 and any(recipient <= holder for holder in holders):
            tx.is_internal_transfer = True
            count += 1
    return count


def set_transfer_by_user(db: Session, tx: Transaction, is_transfer: bool) -> None:
    """Apply the user's decision; undoing a detected pair undoes both sides."""
    if tx.is_internal_transfer and not is_transfer:
        partners = [
            row
            for row in _opposite_transactions(db, tx)
            if row.is_internal_transfer and not row.transfer_set_by_user
        ]
        if len(partners) == 1:
            partners[0].is_internal_transfer = False
    tx.is_internal_transfer = is_transfer
    tx.transfer_set_by_user = True
