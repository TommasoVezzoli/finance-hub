"""What counts as income and spending."""

from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import create_engine, inspect, select, text

from app.connectors import enablebanking
from app.db.init import add_missing_columns
from app.db.models import (
    Account,
    AccountKind,
    Base,
    Category,
    Connection,
    ConnectionStatus,
    Provider,
    Transaction,
    TransactionSource,
)
from app.services import sync
from app.services.crypto import decrypt_dict, encrypt_dict
from app.services.ingest import NormalizedTransaction, ingest_transactions
from app.services.reports import monthly_cashflow, spending_by_category
from app.services.transfers import flag_payments_to_self


def _tx(day, amount, description="x", counterparty=None):
    return NormalizedTransaction(date(2026, 5, day), Decimal(amount), "EUR", description, counterparty)


@pytest.fixture()
def second_account(db):
    account = Account(name="Revolut", kind=AccountKind.checking)
    db.add(account)
    db.commit()
    return account


def _add(db, account, *items):
    return ingest_transactions(db, account, list(items), TransactionSource.api)


def _month(db):
    rows = monthly_cashflow(db)
    return (rows[0]["income"], rows[0]["expenses"]) if rows else (0, 0)


def _category(db, name):
    return db.scalars(select(Category).where(Category.name == name)).one()


def test_transfers_and_exclusions_leave_the_monthly_figures(client, db, checking_account, second_account):
    _add(db, checking_account, _tx(1, "1000"), _tx(2, "-300", "to revolut"), _tx(3, "-40", "dinner"))
    _add(db, second_account, _tx(3, "300", "top up"))
    assert _month(db) == (1000.0, 40.0)

    # Lending money, and a transfer whose other side is not connected
    lent, broker = _add(db, checking_account, _tx(4, "-70", "to a friend"), _tx(5, "-200", "broker"))
    assert _month(db) == (1000.0, 310.0)
    client.patch(f"/api/transactions/{lent.id}", json={"excluded_from_analytics": True})
    broker.category_id = _category(db, "Investments").id  # used to count as an expense
    db.commit()
    assert _month(db) == (1000.0, 40.0)
    assert sum(c["total"] for c in spending_by_category(db, "2026-05")) == 40.0
    assert client.get("/api/transactions?not_counted=true").json()["total"] == 4

    client.patch(f"/api/transactions/{lent.id}", json={"excluded_from_analytics": False})
    assert _month(db) == (1000.0, 110.0)


def test_undoing_a_wrong_match_frees_both_sides_for_good(client, db, checking_account, second_account):
    out = _add(db, checking_account, _tx(2, "-50", "gift"))[0]
    back = _add(db, second_account, _tx(3, "50", "from a friend"))[0]
    assert out.is_internal_transfer and back.is_internal_transfer

    client.patch(f"/api/transactions/{out.id}", json={"is_internal_transfer": False})
    assert _month(db) == (50.0, 50.0)
    _add(db, second_account, _tx(4, "50", "another"))
    assert not out.is_internal_transfer


def test_a_shop_payment_is_not_matched_and_the_closest_date_wins(db, checking_account, second_account):
    shop, far, near = _add(
        db, checking_account, _tx(4, "-30", "ESSELUNGA"), _tx(2, "-30", "a"), _tx(5, "-30", "b")
    )
    _add(db, second_account, _tx(4, "30", "top up"))
    assert [t.is_internal_transfer for t in (shop, far, near)] == [False, False, True]


def test_payments_to_yourself_are_recognised_by_name(db, checking_account):
    own, reverse, other, relative, incoming, decided = _add(
        db,
        checking_account,
        _tx(1, "-10", "a", "Mario Rossi"),
        _tx(2, "-20", "b", "ROSSI MARIO"),
        _tx(3, "-30", "c", "Rossi Srl"),
        _tx(4, "-40", "d", "Anna Rossi"),
        _tx(5, "2000", "e", "Mario Rossi"),
        _tx(6, "-60", "f", "Mario Rossi"),
    )
    decided.transfer_set_by_user = True
    assert flag_payments_to_self(db, {"Herr Mario Luigi Rossi", "Main"}) == 2
    assert own.is_internal_transfer and reverse.is_internal_transfer
    assert not any(t.is_internal_transfer for t in (other, relative, incoming, decided))


def test_deposit_synced_after_a_payment_recognised_by_name(db, checking_account, second_account):
    _add(db, checking_account, _tx(1, "-300", "a", "Mario Rossi"))
    flag_payments_to_self(db, {"Mario Rossi"})
    deposit = _add(db, second_account, _tx(2, "300", "top up"))[0]
    assert deposit.is_internal_transfer
    # The pair is complete, so an equal amount afterwards is real income.
    assert not _add(db, second_account, _tx(3, "300", "refund"))[0].is_internal_transfer


def test_merchant_rule_can_skip_incoming_money(client, db, checking_account):
    sent, received = _add(
        db, checking_account, _tx(1, "-10", "a", "Mario Rossi"), _tx(2, "2000", "b", "Mario Rossi")
    )
    category = _category(db, "Internal Transfer").id
    payload = {"category_id": category, "pattern": "Mario Rossi", "outgoing_only": True}
    assert client.post("/api/rules", json=payload).status_code == 201
    assert (sent.category_id, received.category_id) == (category, None)


def test_bank_sync_learns_the_holder_and_reads_the_other_party(db, monkeypatch):
    details_calls = []

    def bank(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/details"):
            details_calls.append(1)
            return httpx.Response(200, json={"name": "Mario Rossi"})
        if request.url.path.endswith("/balances"):
            return httpx.Response(200, json={"balances": []})

        def item(ref, indicator, creditor, debtor):
            return {
                "entry_reference": ref, "credit_debit_indicator": indicator,
                "booking_date": "2026-05-02", "transaction_amount": {"amount": "10", "currency": "EUR"},
                "creditor": {"name": creditor}, "debtor": {"name": debtor},
            }

        return httpx.Response(200, json={"transactions": [
            item("1", "DBIT", "Mario Rossi", "Mario Rossi"),
            item("2", "CRDT", "Mario Rossi", "Employer GmbH"),
        ]})

    monkeypatch.setattr(enablebanking, "_client", lambda: httpx.Client(
        transport=httpx.MockTransport(bank), base_url="https://bank.test"))
    connection = Connection(
        provider=Provider.enablebanking, name="Bank", status=ConnectionStatus.active,
        encrypted_data=encrypt_dict({"session_id": "s", "accounts": [{"uid": "u", "name": "Bank"}]}),
    )
    db.add(connection)
    db.commit()

    sync.sync_connection(db, connection)
    sync.sync_connection(db, connection)

    assert len(details_calls) == 1  # asked once, then remembered
    assert decrypt_dict(connection.encrypted_data)["accounts"][0]["holder"] == "Mario Rossi"
    sent, received = db.scalars(select(Transaction).order_by(Transaction.external_id)).all()
    assert sent.is_internal_transfer
    assert received.counterparty == "Employer GmbH" and not received.is_internal_transfer
    assert received.description == "Mario Rossi"  # unchanged, or old rows would import again


def test_older_databases_get_the_new_columns():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    new = {
        "accounts": ["start_value", "start_date", "yearly_rate_pct", "monthly_payment"],
        "transactions": ["transfer_set_by_user", "excluded_from_analytics"],
        "category_rules": ["outgoing_only"],
    }
    with engine.begin() as connection:
        for table, columns in new.items():
            for column in columns:
                connection.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
        connection.execute(text("INSERT INTO accounts (id, provider, name, kind, currency, current_balance, is_active) VALUES (1, 'manual', 'Old', 'checking', 'EUR', 5, 1)"))
        connection.execute(text("INSERT INTO transactions (account_id, booking_date, amount, currency, description, source, dedup_hash, is_internal_transfer) VALUES (1, '2026-05-01', -5, 'EUR', 'x', 'csv', 'h', 0)"))

    add_missing_columns(engine)
    add_missing_columns(engine)  # harmless when nothing is missing

    for table, columns in new.items():
        assert set(columns) <= {c["name"] for c in inspect(engine).get_columns(table)}
    with engine.connect() as connection:
        row = connection.execute(select(Transaction.excluded_from_analytics, Transaction.transfer_set_by_user)).one()
    assert tuple(row) == (False, False)
