"""Populate the database with demo data to explore the app before connecting real accounts.

Usage: .venv/bin/python -m scripts.seed_demo   (from backend/)
"""

import random
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.db.init import init_db
from app.db.models import Account, AccountKind, Position, TransactionSource
from app.db.session import SessionLocal
from app.services import networth
from app.services.ingest import NormalizedTransaction, ingest_transactions
from app.services.vault import unlock_in_terminal

random.seed(42)

MERCHANTS = [
    ("PAGAMENTO POS ESSELUNGA MILANO", (-90, -30), 6),
    ("PAGAMENTO POS CONAD CITY", (-45, -15), 4),
    ("DELIVEROO MILANO", (-35, -12), 3),
    ("RISTORANTE DA GINO", (-80, -25), 2),
    ("TRENITALIA SPA", (-60, -10), 2),
    ("ATM MILANO RICARICA", (-22, -22), 1),
    ("NETFLIX.COM", (-13, -13), 1),
    ("SPOTIFY AB", (-11, -11), 1),
    ("AMAZON EU SARL", (-70, -15), 2),
    ("ENEL ENERGIA", (-95, -55), 1),
    ("FARMACIA COMUNALE", (-30, -8), 1),
    ("IKEA ITALIA", (-150, -20), 1),
]


def month_transactions(year: int, month: int) -> list[NormalizedTransaction]:
    items = [
        NormalizedTransaction(
            booking_date=date(year, month, 27),
            amount=Decimal("1850.00"),
            currency="EUR",
            description="EMOLUMENTI STIPENDIO",
        )
    ]
    for desc, (lo, hi), times in MERCHANTS:
        for _ in range(times):
            day = random.randint(1, 28)
            amount = Decimal(str(round(random.uniform(lo, hi), 2)))
            items.append(
                NormalizedTransaction(
                    booking_date=date(year, month, day),
                    amount=amount,
                    currency="EUR",
                    description=desc,
                )
            )
    return items


def main() -> None:
    unlock_in_terminal()
    init_db()
    with SessionLocal() as db:
        if db.query(Account).count() > 0:
            print("Database is not empty; demo seed skipped.")
            return

        checking = Account(
            name="UniCredit My Genius (demo)",
            kind=AccountKind.checking,
            current_balance=Decimal("3240.50"),
        )
        hype = Account(
            name="Hype (demo)", kind=AccountKind.wallet, current_balance=Decimal("260.00")
        )
        paypal = Account(
            name="PayPal (demo)", kind=AccountKind.wallet, current_balance=Decimal("85.20")
        )
        loan = Account(
            name="Prestito auto (demo)",
            kind=AccountKind.liability,
            current_balance=Decimal("4200.00"),
        )
        car = Account(
            name="Auto (demo)",
            kind=AccountKind.asset,
            current_balance=Decimal("14500.00"),
            start_value=Decimal("14500.00"),
            start_date=date.today() - timedelta(days=700),
            yearly_rate_pct=Decimal("15"),
        )
        broker = Account(
            name="Trade Republic (demo)",
            kind=AccountKind.investment,
            current_balance=Decimal("150.00"),
        )
        db.add_all([checking, hype, paypal, loan, car, broker])
        db.flush()

        today = date.today()
        for offset in range(5, -1, -1):
            anchor = date(today.year, today.month, 1) - timedelta(days=offset * 30)
            ingest_transactions(
                db,
                checking,
                month_transactions(anchor.year, anchor.month),
                TransactionSource.csv,
            )

        db.add_all(
            [
                Position(
                    account_id=broker.id,
                    isin="IE00BK5BQT80",
                    name="Vanguard FTSE All-World UCITS ETF",
                    quantity=Decimal("42"),
                    avg_cost=Decimal("105.30"),
                    last_price=Decimal("121.80"),
                    last_price_at=datetime.utcnow(),
                ),
                Position(
                    account_id=broker.id,
                    isin="IE00B4L5Y983",
                    name="iShares Core MSCI World UCITS ETF",
                    quantity=Decimal("25"),
                    avg_cost=Decimal("82.10"),
                    last_price=Decimal("97.45"),
                    last_price_at=datetime.utcnow(),
                ),
            ]
        )
        db.commit()

        # Backfill net worth history with a gentle upward drift.
        for days_ago in range(180, -1, -7):
            snapshot_date = today - timedelta(days=days_ago)
            networth.take_snapshots(db, on=snapshot_date)
            drift = Decimal(str(round(random.uniform(-80, 140), 2)))
            checking.current_balance += drift
            db.commit()

        print("Demo data created: 6 accounts, ~6 months of transactions, 2 positions.")


if __name__ == "__main__":
    main()
