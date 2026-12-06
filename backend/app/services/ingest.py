"""Normalized transaction ingestion with idempotent deduplication.

Every transaction gets a dedup_hash:
- if the provider supplies a stable external_id, hash that (plus account);
- otherwise hash account + date + amount + normalized description, with an
  occurrence counter so that N identical legitimate transactions on the same
  day survive, while re-imports of the same file/period are dropped.
"""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Account, Transaction, TransactionSource
from app.services.categorize import categorize_transactions


@dataclass
class NormalizedTransaction:
    booking_date: date
    amount: Decimal
    currency: str
    description: str
    counterparty: str | None = None
    external_id: str | None = None


def _normalize_description(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def compute_dedup_hash(account_id: int, tx: NormalizedTransaction, occurrence: int) -> str:
    if tx.external_id:
        raw = f"ext|{account_id}|{tx.external_id}"
    else:
        raw = (
            f"content|{account_id}|{tx.booking_date.isoformat()}|{tx.amount:.2f}"
            f"|{_normalize_description(tx.description)}|{occurrence}"
        )
    return hashlib.sha256(raw.encode()).hexdigest()


def ingest_transactions(
    db: Session,
    account: Account,
    items: list[NormalizedTransaction],
    source: TransactionSource,
) -> list[Transaction]:
    """Insert new transactions, skipping ones already present. Returns inserted rows."""
    occurrences: Counter[tuple] = Counter()
    hashes: list[str] = []
    for tx in items:
        key = (tx.booking_date, tx.amount, _normalize_description(tx.description))
        occurrences[key] += 1
        hashes.append(compute_dedup_hash(account.id, tx, occurrences[key]))

    existing = set(
        db.scalars(select(Transaction.dedup_hash).where(Transaction.dedup_hash.in_(hashes)))
    )

    inserted: list[Transaction] = []
    seen_in_batch: set[str] = set()
    for tx, dedup_hash in zip(items, hashes):
        if dedup_hash in existing or dedup_hash in seen_in_batch:
            continue
        seen_in_batch.add(dedup_hash)
        row = Transaction(
            account_id=account.id,
            booking_date=tx.booking_date,
            amount=tx.amount,
            currency=tx.currency or account.currency,
            description=tx.description or "",
            counterparty=tx.counterparty,
            source=source,
            external_id=tx.external_id,
            dedup_hash=dedup_hash,
        )
        db.add(row)
        inserted.append(row)

    categorize_transactions(db, inserted)
    db.flush()
    detect_internal_transfers(db, inserted)
    db.commit()
    return inserted


def detect_internal_transfers(db: Session, new_transactions: list[Transaction]) -> int:
    """Flag pairs of opposite-amount transactions across own accounts within 3 days."""
    count = 0
    for tx in new_transactions:
        if tx.is_internal_transfer:
            continue
        counterpart = db.scalars(
            select(Transaction)
            .where(
                Transaction.account_id != tx.account_id,
                Transaction.amount == -tx.amount,
                Transaction.booking_date.between(
                    date.fromordinal(tx.booking_date.toordinal() - 3),
                    date.fromordinal(tx.booking_date.toordinal() + 3),
                ),
                Transaction.is_internal_transfer.is_(False),
            )
            .limit(1)
        ).first()
        if counterpart is not None:
            tx.is_internal_transfer = True
            counterpart.is_internal_transfer = True
            count += 2
    return count
