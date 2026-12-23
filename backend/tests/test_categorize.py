from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.db.models import Category, CategoryRule, TransactionSource
from app.db.seed import seed_defaults
from app.services.categorize import load_rules, match_category
from app.services.ingest import NormalizedTransaction, ingest_transactions
from scripts.check_bank_fields import report


def category_of(db, description: str) -> str | None:
    category_id = match_category(load_rules(db), description, None)
    if category_id is None:
        return None
    return db.scalars(select(Category.name).where(Category.id == category_id)).one()


@pytest.mark.parametrize(
    "description",
    ["Bonifico conto corrente", "Espresso House Berlin", "Ottimo Store"],
)
def test_keyword_inside_another_word_does_not_match(db, description):
    assert category_of(db, description) is None


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Rent December", "Housing"),
        ("ESSO STATION 114", "Transport"),
        ("LIDL0234 MILANO", "Groceries"),
        ("POS 4411ESSELUNGA", "Groceries"),
        ("McDonalds Hauptbahnhof", "Dining"),
        ("Coop Lombardia", "Groceries"),
        ("AMAZON.DE*AB12", "Shopping"),
    ],
)
def test_merchant_keywords_still_match(db, description, expected):
    assert category_of(db, description) == expected


def test_bank_field_report_prints_counts_only():
    transaction = {
        "merchant_category_code": "5411",
        "bank_transaction_code": {"code": None, "description": None},
        "remittance_information": ["SECRET SHOP 42"],
        "creditor": {"name": "SECRET SHOP"},
        "transaction_amount": {"amount": "987.65"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if "broken-uid" in request.url.path:
            return httpx.Response(429, json={"message": "limit for broken-uid"})
        return httpx.Response(200, json={"transactions": [transaction, {}]})

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="https://test") as client:
        lines = report([("Bank", ["good-uid", "broken-uid"])], client)

    assert lines == [
        "Bank, account 1: 2 transactions checked",
        "    merchant category code: 1",
        "    bank transaction code: 0",
        "    description text: 1",
        "    merchant/counterparty: 1",
        "Bank, account 2: bank request failed (HTTP 429)",
    ]


def test_upgrade_adds_new_merchants_and_categorizes_existing_data(db, checking_account):
    # An older database: no "rewe" rule, built-ins at the same priority as user rules.
    for rule in db.scalars(select(CategoryRule)).all():
        if rule.pattern == "rewe":
            db.delete(rule)
        else:
            rule.priority = 100
    db.commit()
    [tx] = ingest_transactions(
        db,
        checking_account,
        [NormalizedTransaction(date(2026, 12, 1), Decimal("-12.00"), "EUR", "REWE Markt")],
        TransactionSource.api,
    )
    assert tx.category_id is None

    seed_defaults(db)

    assert db.get(Category, tx.category_id).name == "Groceries"
    assert {r.priority for r in db.scalars(select(CategoryRule))} == {190, 200}


def test_seeding_twice_adds_no_duplicate_rules(db):
    before = len(load_rules(db))
    seed_defaults(db)
    assert len(load_rules(db)) == before


def test_your_rule_beats_a_built_in_one(db):
    dining = db.scalars(select(Category).where(Category.name == "Dining")).one()
    db.add(CategoryRule(pattern="Amazon Fresh", category_id=dining.id))
    db.commit()
    assert category_of(db, "AMAZON FRESH BERLIN") == "Dining"


def test_uber_eats_is_dining_not_transport(db):
    assert category_of(db, "UBER EATS ORDER") == "Dining"
    assert category_of(db, "UBER TRIP") == "Transport"
