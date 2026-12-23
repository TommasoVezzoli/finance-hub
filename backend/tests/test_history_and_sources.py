"""Own categories, full bank history, savings the bank does not share, Scalable Capital."""

import json
import subprocess
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.connectors import enablebanking, scalable
from app.db.models import (
    Account,
    Category,
    CategoryRule,
    Connection,
    ConnectionStatus,
    Position,
    Provider,
    Transaction,
    TransactionSource,
)
from app.services import sync
from app.services.crypto import decrypt_dict, encrypt_dict
from app.services.ingest import NormalizedTransaction, ingest_transactions

TODAY = date.today()


def _tx(amount, description, day=TODAY, external_id=None):
    return NormalizedTransaction(day, Decimal(amount), "EUR", description, None, external_id)


def _add(db, account, *items):
    return ingest_transactions(db, account, list(items), TransactionSource.api)


# --- categories


def test_own_categories_can_be_added_renamed_and_deleted(client, db, checking_account):
    created = client.post("/api/categories", json={"name": " Gifts ", "icon": "gift"})
    assert created.status_code == 201
    category = created.json()
    assert (category["name"], category["kind"], category["is_custom"]) == ("Gifts", "expense", True)
    assert client.post("/api/categories", json={"name": "gifts"}).status_code == 409
    assert client.post("/api/categories", json={"name": "  "}).status_code == 422

    [tx] = _add(db, checking_account, _tx("-20", "flower shop"))
    rule = {"category_id": category["id"], "pattern": "flower shop"}
    assert client.post("/api/rules", json=rule).status_code == 201
    db.refresh(tx)
    assert tx.category_id == category["id"]
    spending = client.get(f"/api/dashboard/spending?month={TODAY:%Y-%m}").json()
    assert (spending[0]["category"], spending[0]["icon"]) == ("Gifts", "gift")

    url = f"/api/categories/{category['id']}"
    assert client.patch(url, json={"name": "Presents", "icon": "gift"}).json()["name"] == "Presents"
    assert client.patch(url, json={"name": "Groceries"}).status_code == 409

    assert client.delete(url).status_code == 204
    db.expire_all()
    assert db.get(Transaction, tx.id).category_id is None
    assert not db.scalars(select(CategoryRule).where(CategoryRule.pattern == "flower shop")).all()


def test_built_in_categories_stay(client, db):
    groceries = db.scalars(select(Category).where(Category.name == "Groceries")).one()
    url = f"/api/categories/{groceries.id}"
    assert client.delete(url).status_code == 400
    assert client.patch(url, json={"name": "Food"}).status_code == 400


# --- bank history and reconnecting


class Bank:
    """Enable Banking with made-up answers."""

    def __init__(self, monkeypatch, accounts):
        self.accounts, self.queries, self.items, self.long_history_fails = accounts, [], [], False
        self.state = None
        monkeypatch.setattr(enablebanking, "_client", lambda: httpx.Client(
            transport=httpx.MockTransport(self.answer), base_url="https://bank.test"))

        def start_auth(name, country, state):
            self.asked, self.state = (name, country), state
            return "https://bank.test/login"

        monkeypatch.setattr(enablebanking, "start_auth", start_auth)
        monkeypatch.setattr(enablebanking, "create_session", lambda code: {
            "session_id": "new", "accounts": self.accounts})

    def answer(self, request):
        if request.url.path.endswith("/transactions"):
            self.queries.append(dict(request.url.params))
            if self.long_history_fails and "strategy" in request.url.params:
                return httpx.Response(400, json={"error": "WRONG_TRANSACTIONS_PERIOD"})
            if "continuation_key" not in request.url.params:  # an empty page is not the end
                return httpx.Response(200, json={"transactions": [], "continuation_key": "2"})
            return httpx.Response(200, json={"transactions": self.items})
        if request.url.path.endswith("/balances"):
            return httpx.Response(200, json={"balances": []})
        return httpx.Response(200, json={"name": "Ada Example"})

    @staticmethod
    def item(ref, day, amount, text):
        return {
            "entry_reference": ref, "booking_date": day, "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": amount, "currency": "EUR"},
            "remittance_information": [text],
        }


def _bank_account(uid, iban="DE1", currency="EUR"):
    return {"uid": uid, "account_id": {"iban": iban}, "currency": currency}


def _old_connection(db):
    connection = Connection(
        provider=Provider.enablebanking, name="Revolut", status=ConnectionStatus.active,
        encrypted_data=encrypt_dict({"session_id": "old", "accounts": [
            {"uid": "old-eur", "iban": "DE1", "currency": "EUR", "name": "Revolut", "holder": "Ada Example"},
            {"uid": "old-usd", "iban": "DE1", "currency": "USD", "name": "Revolut USD", "holder": "Ada Example"},
        ]}),
    )
    db.add(connection)
    db.flush()
    for uid, name in (("old-eur", "My Revolut"), ("old-usd", "Dollars")):
        db.add(Account(connection_id=connection.id, provider=connection.provider, name=name,
                       kind="checking", external_id=uid))
    db.commit()
    return connection


def _return_from_bank(client, bank, **params):
    query = {"state": bank.state, **(params or {"code": "c"})}
    return client.get("/api/enablebanking/callback", params=query, follow_redirects=False)


def test_reconnecting_loads_older_history_and_keeps_accounts(client, db, monkeypatch):
    connection = _old_connection(db)
    mine = db.scalars(select(Account).where(Account.name == "My Revolut")).one()
    [kept] = _add(db, mine, _tx("-5", "coffee", date(2026, 11, 2), external_id="a"))
    kept.excluded_from_analytics = True
    db.commit()

    bank = Bank(monkeypatch, [_bank_account("new-usd", currency="USD"), _bank_account("new-eur")])
    # The same coffee under a new reference, plus one from long ago.
    bank.items = [bank.item("b", "2026-11-02", "5", "coffee"), bank.item("c", "2025-01-02", "5", "coffee")]
    assert client.post(f"/api/connections/{connection.id}/reconnect").status_code == 200
    assert bank.asked == ("Revolut", "IT")
    assert _return_from_bank(client, bank).headers["location"].endswith("connected=ok")

    db.expire_all()
    accounts = {a.external_id: a.name for a in db.scalars(select(Account))}
    assert accounts == {"new-eur": "My Revolut", "new-usd": "Dollars"}
    stored = db.scalars(select(Transaction).where(Transaction.account_id == mine.id)
                        .order_by(Transaction.booking_date)).all()
    assert [t.booking_date for t in stored] == [date(2025, 1, 2), date(2026, 11, 2)]
    assert stored[1].excluded_from_analytics
    assert bank.queries[0] == {"strategy": "longest"}

    # Later syncs only ask for recent days again.
    bank.queries.clear()
    sync.sync_connection(db, connection)
    assert "strategy" not in bank.queries[0] and "date_from" in bank.queries[0]


def test_bank_without_long_history_still_syncs(db, monkeypatch):
    bank = Bank(monkeypatch, [])
    bank.long_history_fails = True
    bank.items = [bank.item("a", str(TODAY), "5", "coffee")]
    connection = _old_connection(db)
    data = decrypt_dict(connection.encrypted_data)
    connection.encrypted_data = encrypt_dict({**data, "history_pending": True})
    sync.sync_connection(db, connection)
    assert connection.status == ConnectionStatus.active
    assert db.scalars(select(Transaction)).all()


def test_giving_up_on_reconnecting_changes_nothing(client, db, monkeypatch):
    connection = _old_connection(db)
    bank = Bank(monkeypatch, [_bank_account("new")])
    client.post(f"/api/connections/{connection.id}/reconnect")
    assert _return_from_bank(client, bank, error="access_denied").status_code == 307
    db.refresh(connection)
    assert connection.status == ConnectionStatus.active
    assert decrypt_dict(connection.encrypted_data)["session_id"] == "old"
    assert _return_from_bank(client, bank).status_code == 404  # each link works once


# --- savings


def test_savings_follow_the_transfers(client, db, checking_account):
    old = _add(db, checking_account, _tx("-100", "To EUR Savings", TODAY - timedelta(days=9)))[0]
    _add(db, checking_account, _tx("-7", "Exchanged to EUR"), _tx("-9", "To Max Example"))
    url = f"/api/accounts/{checking_account.id}/savings-texts"
    assert client.get(url).json()["suggestions"] == [{"text": "To EUR Savings", "count": 1}]
    texts = "To EUR Savings\nFrom EUR Savings"
    assert client.get(url, params={"texts": texts}).json()["count"] == 1

    created = client.post("/api/accounts", json={
        "name": "Revolut savings", "kind": "checking", "current_balance": "1000",
        "linked_account_id": checking_account.id, "linked_texts": texts})
    assert created.status_code == 201
    saved = db.get(Account, created.json()["id"])
    db.refresh(old)
    assert old.is_internal_transfer and saved.current_balance == 1000

    from app.services.savings import update_linked_accounts

    # Money in, money out, and older history that is already part of the 1000.
    _add(db, checking_account, _tx("-50", "To EUR Savings"), _tx("20", "From EUR Savings"),
         _tx("-300", "To EUR Savings", TODAY - timedelta(days=200)))
    for _ in range(2):  # running it again must not count twice
        update_linked_accounts(db)
        assert saved.current_balance == 1030

    client.patch(f"/api/accounts/{saved.id}", json={"current_balance": "1031.5"})
    update_linked_accounts(db)
    assert saved.current_balance == Decimal("1031.5")

    # Without the bank account the last balance stays.
    _add(db, checking_account, _tx("-10", "To EUR Savings"))
    update_linked_accounts(db)
    client.delete(f"/api/accounts/{checking_account.id}")
    update_linked_accounts(db)
    db.refresh(saved)
    assert saved.current_balance == Decimal("1041.5") and saved.linked_account_id is None


def test_a_link_needs_both_parts(client, checking_account):
    entry = {"name": "S", "kind": "checking", "linked_account_id": checking_account.id}
    assert client.post("/api/accounts", json=entry).status_code == 422
    entry |= {"linked_texts": "To", "linked_account_id": 999}
    assert client.post("/api/accounts", json=entry).status_code == 404


# --- Scalable Capital


@pytest.fixture()
def program(monkeypatch, tmp_path):
    exe = tmp_path / "scalable-cli.exe"
    exe.write_text("")
    monkeypatch.setattr(scalable, "program_path", lambda: exe)
    fake = SimpleNamespace(calls=[], error=None, cash=12.5, savings=None, items=[
        {"isin": "IE00B4L5Y983", "name": "World ETF", "quantity": 10.5, "fifo_price": 80.1,
         "valuation": 1050, "valuation_currency": "EUR"},
        {"isin": "US0378331005", "name": "Apple", "quantity": 1, "fifo_price": None, "valuation": None,
         "quote_mid_price": 200, "quote_currency": "USD"},
    ], crypto=[{"name": "Bitcoin", "etp_positions": [
        {"isin": "DE000A27Z304", "name": "BTC ETP", "position": {"filled": 2}}]}])

    def run(args, **options):
        fake.calls.append(tuple(args[1:]))
        if fake.error:
            answer = {"ok": False, "error": {"code": fake.error, "message": "m"}}
        elif args[1] == "overnight" and not isinstance(fake.savings, dict):
            answer = {"ok": False, "error": {
                "code": "overnight_selection_required",
                "message": fake.savings or "no accessible overnight accounts found"}}
        elif args[1] == "overnight":
            answer = {"ok": True, "data": {"savings_account_id": "s1", "result": fake.savings}}
        else:
            data = {
                "portfolios": {"portfolios": [{"portfolio_id": "p1"}]},
                "holdings": {"items": fake.items, "crypto_items": fake.crypto},
                "cash-breakdown": {"cash_balance": fake.cash},
            }[args[2]]
            answer = {"ok": True, "data": data}
        return subprocess.CompletedProcess(args, 0, json.dumps(answer), "")

    monkeypatch.setattr(scalable.subprocess, "run", run)
    return fake


def test_scalable_holdings_and_cash(client, db, program):
    assert client.get("/api/connections/scalable/status").json()["installed"]
    assert client.post("/api/connections/scalable/connect").status_code == 200
    account = db.scalars(select(Account)).one()
    assert (account.provider, account.current_balance) == (Provider.scalable, Decimal("12.5"))
    held = {p.name: p for p in db.scalars(select(Position))}
    assert held["World ETF"].quantity == Decimal("10.5") and held["World ETF"].last_price == 100
    assert held["Apple"].last_price is None  # a dollar price is not a euro price
    assert held["BTC ETP"].quantity == 2

    # Only ever reads.
    assert {call[:2] for call in program.calls} == {
        ("broker", "portfolios"), ("broker", "holdings"), ("broker", "cash-breakdown"),
        ("overnight", "--json")}

    # Unknown cash keeps the last figure, a sold holding goes away, connecting twice is fine.
    program.cash, program.items = None, program.items[:1]
    client.post("/api/connections/scalable/connect")
    db.refresh(account)
    assert account.current_balance == Decimal("12.5") and held["Apple"].quantity == 0
    assert len(db.scalars(select(Connection)).all()) == 1


def test_scalable_problems_are_explained_and_lose_nothing(client, db, program):
    program.error = "no_session"
    refused = client.post("/api/connections/scalable/connect")
    assert refused.status_code == 502 and "log in" in refused.json()["detail"]
    assert not db.scalars(select(Connection)).all()

    program.error = None
    client.post("/api/connections/scalable/connect")
    program.error = "refresh_relogin_required"
    client.post("/api/connections/scalable/connect")
    assert db.scalars(select(Connection)).one().status == ConnectionStatus.expired

    program.error, program.items = None, [{"isin": "IE00B4L5Y983", "quantity": None}]
    assert client.post("/api/connections/scalable/connect").status_code == 502
    assert all(p.quantity > 0 for p in db.scalars(select(Position)))


def test_scalable_overnight_savings_count_as_cash(client, db, program):
    # An empty broker portfolio next to savings.
    program.items, program.crypto, program.cash = [], [], None
    program.savings = {"balance": "2500.75"}
    assert client.post("/api/connections/scalable/connect").status_code == 200
    savings = db.scalars(select(Account).where(Account.name == "Scalable savings")).one()
    assert savings.current_balance == Decimal("2500.75")
    summary = client.get("/api/dashboard/summary").json()
    assert (summary["cash"], summary["investments"]) == (2500.75, 0)

    # Unknown is not zero, and later syncs update the same account.
    for reported, expected in ((None, "2500.75"), ("2600", "2600")):
        program.savings = {"balance": reported}
        client.post("/api/connections/scalable/connect")
        db.refresh(savings)
        assert savings.current_balance == Decimal(expected)
    assert len(db.scalars(select(Account)).all()) == 2

    program.savings = "multiple active overnight accounts found"
    refused = client.post("/api/connections/scalable/connect")
    assert refused.status_code == 502 and "several overnight" in refused.json()["detail"]
