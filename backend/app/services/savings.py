"""Savings accounts the bank does not share, followed through the transfers to them.

Revolut, for example, usually shares only the current account. Money moved to savings still
shows up there, so a balance entered once can be kept up to date from those transfers.
Interest does not pass through the current account: it shows after the next correction.
"""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Account, Transaction

_LOOKS_LIKE_SAVINGS = re.compile(
    r"saving|pocket|vault|flexible|spare change|round.?up|tagesgeld|sparen|spar(konto|ziel)"
    r"|tresor|risparmi|salvadanaio|conto deposito|^(to|from) (eur|usd|gbp|chf)\b",
    re.IGNORECASE,
)


def split_texts(texts: str | None) -> list[str]:
    return [t.strip().lower() for t in (texts or "").splitlines() if t.strip()]


def _matches(tx: Transaction, texts: list[str]) -> bool:
    """Only the start counts: "To EUR" must not match "Exchanged to EUR"."""
    description, counterparty = (tx.description or "").lower(), (tx.counterparty or "").lower()
    return any(description.startswith(t) or counterparty.startswith(t) for t in texts)


def matching_transactions(db: Session, account_id: int, texts: str) -> list[Transaction]:
    wanted = split_texts(texts)
    if not wanted:
        return []
    rows = db.scalars(
        select(Transaction)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.booking_date.desc(), Transaction.id.desc())
    )
    return [tx for tx in rows if _matches(tx, wanted)]


def suggest_texts(db: Session, account_id: int) -> list[dict]:
    """Descriptions that look like savings transfers, without references that change."""
    groups: dict[str, list[Decimal]] = defaultdict(list)
    for tx in db.scalars(select(Transaction).where(Transaction.account_id == account_id)):
        text = re.split(r"\d|\bMB:", tx.description or "")[0].strip(" :·-*#")
        if len(text) >= 3 and _LOOKS_LIKE_SAVINGS.search(text):
            groups[text].append(tx.amount)
    return sorted(
        ({"text": text, "count": len(amounts)} for text, amounts in groups.items()),
        key=lambda group: -group["count"],
    )


def restart_from(db: Session, account: Account, balance: Decimal) -> None:
    """Take a balance you know to be right; only later transfers change it."""
    account.current_balance = account.linked_base = balance
    account.linked_date = date.today()
    account.linked_after_tx = db.scalar(select(func.max(Transaction.id))) or 0


def stop_following(db: Session, account_id: int) -> None:
    """Before an account is deleted: savings that followed it keep their last balance."""
    for account in db.scalars(select(Account).where(Account.linked_account_id == account_id)):
        account.linked_account_id = account.linked_texts = None


def update_linked_accounts(db: Session) -> None:
    """Bring followed savings up to date and mark their transfers as such."""
    for account in db.scalars(select(Account).where(Account.linked_account_id.is_not(None))):
        moved = Decimal("0")
        for tx in matching_transactions(db, account.linked_account_id, account.linked_texts):
            if not tx.transfer_set_by_user:
                tx.is_internal_transfer = True
            # Older history that arrives later is already part of the balance you entered.
            if tx.id > account.linked_after_tx and tx.booking_date >= account.linked_date:
                moved -= tx.amount
        account.current_balance = account.linked_base + moved
    db.commit()
