"""Net worth aggregation and daily balance snapshots."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Account, AccountKind, BalanceSnapshot, Position

CASH_KINDS = {AccountKind.checking, AccountKind.card, AccountKind.wallet}


def positions_value(account: Account) -> Decimal:
    """Market value of positions. Unpriced positions (e.g. unlisted funds)
    are valued at average cost."""
    total = Decimal("0")
    for p in account.positions:
        price = p.last_price if p.last_price is not None else p.avg_cost
        if price is not None:
            total += p.quantity * price
    return total


def investment_value(account: Account) -> Decimal:
    """Market value of positions plus any cash balance held at the broker."""
    return Decimal(account.current_balance or 0) + positions_value(account)


def account_value(account: Account, on: date | None = None) -> Decimal:
    if account.kind == AccountKind.investment:
        return investment_value(account)
    scheduled = account.scheduled_value(on or date.today())
    return scheduled if scheduled is not None else Decimal(account.current_balance or 0)


def summary(db: Session) -> dict:
    accounts = db.scalars(select(Account).where(Account.is_active.is_(True))).all()
    cash = Decimal("0")
    investments = Decimal("0")
    belongings = Decimal("0")
    debts = Decimal("0")
    per_account = []
    for acc in accounts:
        value = account_value(acc)
        if acc.kind == AccountKind.liability:
            debts += value
        elif acc.kind == AccountKind.asset:
            belongings += value
        elif acc.kind == AccountKind.investment:
            # Broker cash counts as cash; only the positions are "investments".
            cash += Decimal(acc.current_balance or 0)
            investments += positions_value(acc)
        else:
            cash += value
        per_account.append(
            {
                "id": acc.id,
                "name": acc.name,
                "provider": acc.provider.value,
                "kind": acc.kind.value,
                "currency": acc.currency,
                "value": float(value),
                # Part of `value` that counts as cash rather than investments.
                "broker_cash": float(acc.current_balance or 0)
                if acc.kind == AccountKind.investment
                else 0.0,
                "last_synced_at": acc.last_synced_at.isoformat() if acc.last_synced_at else None,
            }
        )
    # Liabilities are stored as positive "amount owed". `liquid` is what could be spent
    # or sold quickly: no belongings, debts not subtracted.
    liquid = cash + investments
    return {
        "net_worth": float(liquid + belongings - debts),
        "liquid": float(liquid),
        "cash": float(cash),
        "investments": float(investments),
        "belongings": float(belongings),
        "debts": float(debts),
        "accounts": per_account,
    }


def take_snapshots(db: Session, on: date | None = None) -> None:
    """Record today's value of every active account (idempotent per day)."""
    on = on or date.today()
    accounts = db.scalars(select(Account).where(Account.is_active.is_(True))).all()
    for acc in accounts:
        value = account_value(acc, on)
        existing = db.scalars(
            select(BalanceSnapshot).where(
                BalanceSnapshot.account_id == acc.id, BalanceSnapshot.date == on
            )
        ).first()
        if existing:
            existing.balance = value
        else:
            db.add(BalanceSnapshot(account_id=acc.id, date=on, balance=value))
    db.commit()


def history(db: Session, days: int = 365) -> list[dict]:
    """Daily net worth series built from snapshots (carrying forward gaps).
    Debts are subtracted, matching summary(). Scheduled accounts use their schedule, so
    a car added today does not look like a sudden gain."""
    since = date.today() - timedelta(days=days)
    rows = db.execute(
        select(BalanceSnapshot, Account)
        .join(Account, Account.id == BalanceSnapshot.account_id)
        .where(BalanceSnapshot.date >= since)
        .order_by(BalanceSnapshot.date)
    ).all()
    if not rows:
        return []

    dates = sorted({snap.date for snap, _ in rows})
    accounts = {account.id: account for _, account in rows}
    latest: dict[int, Decimal] = {}
    by_date: dict[date, list[BalanceSnapshot]] = {}
    for snap, _ in rows:
        by_date.setdefault(snap.date, []).append(snap)

    series = []
    for d in dates:
        for snap in by_date.get(d, []):
            latest[snap.account_id] = Decimal(snap.balance)
        net = Decimal("0")
        for account in accounts.values():
            value = account.scheduled_value(d)
            if value is None:
                value = latest.get(account.id, Decimal("0"))
            net += -value if account.kind == AccountKind.liability else value
        series.append({"date": d.isoformat(), "net_worth": float(net)})
    return series
