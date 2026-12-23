"""Enable Banking (https://enablebanking.com) PSD2 connector.

Auth model: requests are signed with the application's RS256 private key
(JWT, kid = application id). User consent is established via a redirect flow:
start_auth() returns a bank URL; the callback exchanges the returned code for
a session whose account uids we store (encrypted) on the connection.
"""

import logging
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import jwt

from app.config import BASE_DIR, settings
from app.connectors.base import (
    Connector,
    ConnectorError,
    ConsentExpiredError,
    NormalizedAccount,
    RateLimitedError,
    SyncResult,
)
from app.db.models import AccountKind
from app.services.ingest import NormalizedTransaction
from app.services.vault import vault

logger = logging.getLogger(__name__)

RECENT_DAYS = 89  # what banks still answer long after the consent
PAGE_CAP = 200

API_BASE = "https://api.enablebanking.com"
CONSENT_DAYS = 90  # PSD2 standard consent validity


def _signed_jwt() -> str:
    if not settings.enable_banking_app_id or not settings.enable_banking_private_key_path:
        raise ConnectorError(
            "Enable Banking is not configured: set ENABLE_BANKING_APP_ID and "
            "ENABLE_BANKING_PRIVATE_KEY_PATH in backend/.env"
        )
    # Relative paths are relative to backend/. A key file, if there is one, wins over the
    # sealed copy, so a renewed key can be dropped in.
    key_path = BASE_DIR / settings.enable_banking_private_key_path
    key = key_path.read_text() if key_path.exists() else vault.secret("enable_banking_key")
    if key is None:
        raise ConnectorError(f"Enable Banking key file not found: {key_path.name}")
    now = int(time.time())
    return jwt.encode(
        {"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 3600},
        key,
        algorithm="RS256",
        headers={"kid": settings.enable_banking_app_id},
    )


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=API_BASE,
        headers={"Authorization": f"Bearer {_signed_jwt()}"},
        timeout=30,
    )


def list_aspsps(country: str | None = None) -> list[dict]:
    with _client() as client:
        resp = client.get("/aspsps", params={"country": country or settings.enable_banking_country})
        resp.raise_for_status()
        return resp.json().get("aspsps", [])


def start_auth(aspsp_name: str, aspsp_country: str, state: str) -> str:
    """Begin the consent flow; returns the bank's authorization URL."""
    valid_until = datetime.now(timezone.utc) + timedelta(days=CONSENT_DAYS)
    payload = {
        "access": {"valid_until": valid_until.isoformat()},
        "aspsp": {"name": aspsp_name, "country": aspsp_country},
        "state": state,
        "redirect_url": settings.enable_banking_redirect_url,
        "psu_type": "personal",
    }
    with _client() as client:
        resp = client.post("/auth", json=payload)
        if resp.status_code >= 400:
            raise ConnectorError(f"Enable Banking auth start failed: {resp.text}")
        return resp.json()["url"]


def create_session(code: str) -> dict:
    """Exchange the redirect code for a session: returns session_id, accounts, access."""
    with _client() as client:
        resp = client.post("/sessions", json={"code": code})
        if resp.status_code >= 400:
            raise ConnectorError(f"Enable Banking session creation failed: {resp.text}")
        return resp.json()


def get_session(session_id: str) -> dict:
    with _client() as client:
        resp = client.get(f"/sessions/{session_id}")
        if resp.status_code >= 400:
            raise ConnectorError(f"Enable Banking session fetch failed: {resp.text}")
        return resp.json()


def _map_cash_kind(eb_account: dict) -> AccountKind:
    usage = (eb_account.get("usage") or "").upper()
    cash_type = (eb_account.get("cash_account_type") or "").upper()
    if cash_type == "CARD":
        return AccountKind.card
    if usage == "ORGA":
        return AccountKind.checking
    return AccountKind.checking


class EnableBankingConnector(Connector):
    def __init__(self, connection_data: dict):
        # Stored at consent time: {"session_id": ..., "accounts": [{"uid", "name", "currency", ...}]}
        self.data = connection_data
        self.session_id = connection_data.get("session_id")
        self.accounts = connection_data.get("accounts", [])
        self.aspsp_name = connection_data.get("aspsp_name") or "Bank"
        if not self.session_id or not self.accounts:
            raise ConsentExpiredError("No active Enable Banking session; reconnect the bank")

    def fetch(self, since: date | None = None) -> SyncResult:
        since = since or (date.today() - timedelta(days=RECENT_DAYS))
        # Set when you have just approved access: many banks hand out more than 90 days
        # only during the first hour or so.
        full_history = bool(self.data.get("history_pending"))
        results: list[NormalizedAccount] = []
        data_changed = False
        with _client() as client:
            for acc in self.accounts:
                uid = acc["uid"]
                if "holder" not in acc:  # connected before holder names were stored
                    data_changed |= self._add_holder(client, acc)
                balance, extra_negative = self._fetch_balances(client, uid)
                transactions = (
                    self._fetch_full_history(client, uid, since)
                    if full_history
                    else self._fetch_transactions(client, uid, since)
                )
                results.append(
                    NormalizedAccount(
                        external_id=uid,
                        name=acc.get("name") or acc.get("iban") or "Bank account",
                        kind=_map_cash_kind(acc),
                        currency=acc.get("currency") or "EUR",
                        balance=balance,
                        transactions=transactions,
                    )
                )
                # UniCredit reports drawn credit lines ("linea di credito") as an
                # additional negative balance on the same account; track it as a
                # standalone liability so it counts against net worth.
                for i, owed in enumerate(extra_negative):
                    results.append(
                        NormalizedAccount(
                            external_id=f"{uid}:credit-line:{i}",
                            name=f"{self.aspsp_name} linea di credito",
                            kind=AccountKind.liability,
                            currency=acc.get("currency") or "EUR",
                            balance=abs(owed),
                        )
                    )
        if full_history:
            del self.data["history_pending"]
            data_changed = True
        return SyncResult(accounts=results, connection_data=self.data if data_changed else None)

    @staticmethod
    def _add_holder(client: httpx.Client, acc: dict) -> bool:
        """Best effort: the name is only used to recognise payments to yourself."""
        try:
            resp = client.get(f"/accounts/{acc['uid']}/details")
            resp.raise_for_status()
            acc["holder"] = resp.json().get("name")
            return True
        except (httpx.HTTPError, ValueError):
            logger.info("account holder name not available, will retry on the next sync")
            return False

    def _fetch_balances(self, client: httpx.Client, uid: str) -> tuple[Decimal, list[Decimal]]:
        """Primary balance plus any extra negative balances (drawn credit lines)."""
        resp = client.get(f"/accounts/{uid}/balances")
        self._raise_for_consent(resp)
        balances = resp.json().get("balances", [])
        if not balances:
            return Decimal("0"), []
        # Prefer the interim/expected booked balance when multiple types are returned.
        preferred_order = ["XPCD", "ITBD", "CLBD", "ITAV", "CLAV"]
        balances.sort(
            key=lambda b: preferred_order.index(b.get("balance_type"))
            if b.get("balance_type") in preferred_order
            else len(preferred_order)
        )
        primary = Decimal(str(balances[0]["balance_amount"]["amount"]))
        extra_negative = [
            amount
            for b in balances[1:]
            if b.get("balance_type") == balances[0].get("balance_type")
            and (amount := Decimal(str(b["balance_amount"]["amount"]))) < 0
        ]
        return primary, extra_negative

    def _fetch_full_history(
        self, client: httpx.Client, uid: str, since: date
    ) -> list[NormalizedTransaction]:
        """Everything the bank is willing to share, or at least the recent part."""
        try:
            return self._fetch_transactions(client, uid, None)
        except RateLimitedError:
            raise  # asking again would not help; the next sync tries the full history again
        except (ConnectorError, httpx.HTTPError) as exc:
            logger.warning("full history not available (%s), fetching recent transactions",
                           type(exc).__name__)
            return self._fetch_transactions(client, uid, since)

    def _fetch_transactions(
        self, client: httpx.Client, uid: str, since: date | None
    ) -> list[NormalizedTransaction]:
        """Transactions since a day, or the longest history the bank offers for None."""
        items: list[NormalizedTransaction] = []
        continuation: str | None = None
        for _ in range(PAGE_CAP):
            params: dict = {"date_from": since.isoformat()} if since else {"strategy": "longest"}
            if continuation:
                params["continuation_key"] = continuation
            resp = client.get(f"/accounts/{uid}/transactions", params=params)
            self._raise_for_consent(resp)
            data = resp.json()
            for tx in data.get("transactions", []):
                if (tx.get("status") or "BOOK") not in ("BOOK", "VALU"):
                    continue  # skip pending
                amount = Decimal(str(tx["transaction_amount"]["amount"]))
                if tx.get("credit_debit_indicator") == "DBIT":
                    amount = -abs(amount)
                remittance = " ".join(tx.get("remittance_information") or [])
                creditor = (tx.get("creditor") or {}).get("name")
                debtor = (tx.get("debtor") or {}).get("name")
                # The other party receives what goes out and sends what comes in.
                counterparty = (debtor or creditor) if amount > 0 else (creditor or debtor)
                # Prefer the date the purchase actually happened over the (often
                # later) booking/settlement date, so monthly stats land right.
                booking = tx.get("transaction_date") or tx.get("booking_date") or tx.get("value_date")
                if not booking:
                    continue
                items.append(
                    NormalizedTransaction(
                        booking_date=date.fromisoformat(booking),
                        amount=amount,
                        currency=tx["transaction_amount"].get("currency", "EUR"),
                        # Part of the dedup hash: changing it would import old rows again.
                        description=remittance or creditor or debtor or "Transaction",
                        counterparty=counterparty,
                        external_id=tx.get("entry_reference"),
                    )
                )
            continuation = data.get("continuation_key")
            if not continuation:
                break
        return items

    @staticmethod
    def _raise_for_consent(resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            raise ConsentExpiredError(
                "Bank consent expired or revoked; reconnect the bank from the Accounts page"
            )
        if resp.status_code == 429:
            raise RateLimitedError(
                "The bank's daily PSD2 access limit was reached (~4 unattended syncs/day). "
                "Existing data is unchanged; it will refresh on a later sync."
            )
        if resp.status_code >= 400:
            raise ConnectorError(f"Enable Banking error {resp.status_code}: {resp.text[:300]}")
