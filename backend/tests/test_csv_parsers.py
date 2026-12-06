from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.connectors.csv_import import parse_amount, parse_date, parse_with_preset

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_parse_amount_formats():
    assert parse_amount("1.234,56") == Decimal("1234.56")
    assert parse_amount("-10,99") == Decimal("-10.99")
    assert parse_amount("1,234.56") == Decimal("1234.56")
    assert parse_amount("-200.00") == Decimal("-200.00")
    assert parse_amount("€ 49,90") == Decimal("49.90")


def test_parse_date_formats():
    assert parse_date("03/05/2026") == date(2026, 5, 3)
    assert parse_date("2026-05-02") == date(2026, 5, 2)
    assert parse_date("2026-05-02T10:30:00") == date(2026, 5, 2)


def test_paypal_preset_skips_currency_conversion():
    items = parse_with_preset("paypal", load("paypal_it.csv"))
    assert len(items) == 3  # conversion row dropped
    spotify = items[0]
    assert spotify.amount == Decimal("-10.99")
    assert spotify.booking_date == date(2026, 5, 3)
    assert spotify.external_id == "TX1001"
    assert "Spotify" in spotify.description


def test_hype_preset():
    items = parse_with_preset("hype", load("hype.csv"))
    assert len(items) == 3
    assert items[0].amount == Decimal("-42.37")
    assert "ESSELUNGA" in items[0].description


def test_trade_republic_preset():
    items = parse_with_preset("trade_republic", load("trade_republic.csv"))
    assert len(items) == 3
    assert items[0].amount == Decimal("-200.00")
    assert "IE00BK5BQT80" in items[0].description


def test_generic_preset_autodetects_unicredit_columns():
    items = parse_with_preset("generic", load("unicredit_generic.csv"))
    assert len(items) == 4
    salary = next(i for i in items if i.amount > 0)
    assert salary.amount == Decimal("1850.00")
    assert salary.booking_date == date(2026, 5, 5)


def test_parse_amount_thousands_without_decimals():
    # A lone separator followed by three digits is a thousands separator.
    assert parse_amount("1.500") == Decimal("1500")
    assert parse_amount("-1,500") == Decimal("-1500")
    assert parse_amount("1.234.567") == Decimal("1234567")
    # ...but not when it is clearly a decimal.
    assert parse_amount("0.125") == Decimal("0.125")
    assert parse_amount("12,30") == Decimal("12.30")
    assert parse_amount("1234.567") == Decimal("1234.567")


def test_generic_preset_does_not_read_value_date_as_currency():
    # UniCredit exports carry a "Data Valuta" (value date) column next to the booking date.
    items = parse_with_preset("generic", load("unicredit_generic.csv"))
    assert items
    assert all(tx.currency == "EUR" for tx in items)
