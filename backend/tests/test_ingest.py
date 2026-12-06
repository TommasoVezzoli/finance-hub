from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.connectors.csv_import import parse_with_preset
from app.db.models import Account, AccountKind, Category, Transaction, TransactionSource
from app.services.ingest import NormalizedTransaction, ingest_transactions

FIXTURES = Path(__file__).parent / "fixtures"


def _tx(day: int, amount: str, desc: str, external_id: str | None = None):
    return NormalizedTransaction(
        booking_date=date(2026, 5, day),
        amount=Decimal(amount),
        currency="EUR",
        description=desc,
        external_id=external_id,
    )


def test_reimport_is_idempotent(db, checking_account):
    batch = [_tx(2, "-54.30", "POS ESSELUNGA"), _tx(5, "1850.00", "STIPENDIO")]
    first = ingest_transactions(db, checking_account, batch, TransactionSource.csv)
    second = ingest_transactions(db, checking_account, batch, TransactionSource.csv)
    assert len(first) == 2
    assert len(second) == 0
    assert len(db.scalars(select(Transaction)).all()) == 2


def test_identical_same_day_transactions_both_survive(db, checking_account):
    batch = [_tx(2, "-2.50", "COFFEE BAR"), _tx(2, "-2.50", "COFFEE BAR")]
    inserted = ingest_transactions(db, checking_account, batch, TransactionSource.csv)
    assert len(inserted) == 2
    # ...but re-importing the same pair adds nothing
    assert ingest_transactions(db, checking_account, batch, TransactionSource.csv) == []


def test_external_id_wins_over_content(db, checking_account):
    # Same external id with slightly different description (bank reworded it)
    first = ingest_transactions(
        db, checking_account, [_tx(2, "-10.00", "CARD PAYMENT", "EXT-1")], TransactionSource.api
    )
    second = ingest_transactions(
        db, checking_account, [_tx(2, "-10.00", "Card payment (settled)", "EXT-1")], TransactionSource.api
    )
    assert len(first) == 1
    assert len(second) == 0


def test_csv_fixture_reimport_end_to_end(db, checking_account):
    content = (FIXTURES / "unicredit_generic.csv").read_bytes()
    items = parse_with_preset("generic", content)
    assert len(ingest_transactions(db, checking_account, items, TransactionSource.csv)) == 4
    assert len(ingest_transactions(db, checking_account, items, TransactionSource.csv)) == 0
    # the two identical ESSELUNGA rows on different days are distinct
    rows = db.scalars(select(Transaction)).all()
    assert len(rows) == 4


def test_auto_categorization_applies_seeded_rules(db, checking_account):
    items = [_tx(2, "-54.30", "PAGAMENTO POS ESSELUNGA MILANO"), _tx(5, "1850.00", "EMOLUMENTI STIPENDIO")]
    inserted = ingest_transactions(db, checking_account, items, TransactionSource.csv)
    categories = {db.get(Category, t.category_id).name for t in inserted if t.category_id}
    assert "Groceries" in categories
    assert "Salary" in categories


def test_internal_transfer_detection(db, checking_account):
    other = Account(name="Hype", kind=AccountKind.wallet, currency="EUR")
    db.add(other)
    db.commit()
    ingest_transactions(
        db, checking_account, [_tx(10, "-300.00", "Bonifico verso Hype")], TransactionSource.csv
    )
    ingest_transactions(db, other, [_tx(11, "300.00", "Ricarica da conto")], TransactionSource.csv)
    rows = db.scalars(select(Transaction)).all()
    assert all(r.is_internal_transfer for r in rows)
