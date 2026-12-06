from datetime import date
from decimal import Decimal

from app.db.models import Account, AccountKind, Position
from app.services import networth


def _accounts(db):
    checking = Account(
        name="UniCredit", kind=AccountKind.checking, current_balance=Decimal("2500.00")
    )
    wallet = Account(name="Hype", kind=AccountKind.wallet, current_balance=Decimal("150.00"))
    loan = Account(
        name="Student loan", kind=AccountKind.liability, current_balance=Decimal("1000.00")
    )
    broker = Account(
        name="Trade Republic", kind=AccountKind.investment, current_balance=Decimal("100.00")
    )
    db.add_all([checking, wallet, loan, broker])
    db.flush()
    db.add(
        Position(
            account_id=broker.id,
            isin="IE00BK5BQT80",
            name="Vanguard FTSE All-World",
            quantity=Decimal("10"),
            avg_cost=Decimal("100.00"),
            last_price=Decimal("120.50"),
        )
    )
    db.commit()


def test_summary_math(db):
    _accounts(db)
    s = networth.summary(db)
    # Broker cash (100) counts as cash; investments are positions only.
    assert s["cash"] == 2650.0 + 100.0
    assert s["investments"] == 10 * 120.50
    assert s["debts"] == 1000.0
    # Headline net worth is liquid wealth: debts reported but not subtracted.
    assert s["net_worth"] == 2750.0 + 1205.0


def test_snapshots_and_history(db):
    _accounts(db)
    networth.take_snapshots(db, on=date(2026, 6, 1))
    networth.take_snapshots(db, on=date(2026, 6, 2))
    # idempotent per day
    networth.take_snapshots(db, on=date(2026, 6, 2))
    series = networth.history(db, days=3650)
    assert len(series) == 2
    # cash 2650 + broker (100 + 1205) — the loan is snapshotted but excluded.
    assert series[-1]["net_worth"] == 3955.0
