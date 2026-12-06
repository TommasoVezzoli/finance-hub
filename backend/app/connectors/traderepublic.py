"""Trade Republic connector built on the unofficial pytr library (tested with pytr 0.4.9).

Trade Republic has no official public API; pytr speaks the same protocol as
app.traderepublic.com. Login is phone + PIN, then a 4-digit code; pytr passes
Trade Republic's AWS WAF check with a headless Playwright browser (chromium
must be installed once: `python -m playwright install chromium`).

The web-session cookies pytr creates are kept under data/tr/ and reused for
syncs until Trade Republic invalidates them, then the user re-pairs.

Everything here is best-effort and read-only: portfolio positions, cash
balance and the transaction timeline. If Trade Republic changes the protocol,
sync fails gracefully and CSV import remains the fallback.
"""

import asyncio
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.config import DATA_DIR
from app.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedAccount,
    NormalizedPosition,
    SyncResult,
)
from app.db.models import AccountKind
from app.services.ingest import NormalizedTransaction

logger = logging.getLogger(__name__)

TR_DIR = DATA_DIR / "tr"
SUBSCRIPTION_TIMEOUT = 20
TIMELINE_PAGE_CAP = 30

# initiate_weblogin/complete_weblogin must happen on the SAME instance: the
# process id and session cookies live in memory between the two HTTP calls.
_pending_logins: dict[str, object] = {}


def _make_api(phone_no: str, pin: str):
    try:
        from pytr.api import TradeRepublicApi
    except ImportError as exc:
        raise ConnectorError("pytr is not installed (pip install pytr)") from exc

    TR_DIR.mkdir(parents=True, exist_ok=True)
    return TradeRepublicApi(
        phone_no=phone_no,
        pin=pin,
        locale="en",
        save_cookies=True,
        credentials_file=str(TR_DIR / "credentials"),
        cookies_file=str(TR_DIR / "cookies.txt"),
    )


def start_login(phone_no: str, pin: str) -> int:
    """Begin web login; Trade Republic sends a 4-digit code. Returns countdown seconds."""
    api = _make_api(phone_no, pin)
    try:
        countdown = int(api.initiate_weblogin())
    except Exception as exc:
        raise ConnectorError(f"Trade Republic login failed: {exc}") from exc
    _pending_logins[phone_no] = api
    return countdown


def complete_login(phone_no: str, pin: str, code: str) -> None:
    """Confirm the 4-digit code; pytr persists session cookies for future syncs."""
    api = _pending_logins.get(phone_no)
    if api is None:
        raise ConnectorError("Login session not found; press 'Send code' again")
    try:
        api.complete_weblogin(code)  # saves cookies via save_websession()
    except Exception as exc:
        raise ConnectorError(f"Trade Republic code verification failed: {exc}") from exc
    finally:
        _pending_logins.pop(phone_no, None)


class TradeRepublicConnector(Connector):
    def __init__(self, connection_data: dict):
        self.phone_no = connection_data.get("phone_no")
        self.pin = connection_data.get("pin")
        if not self.phone_no or not self.pin:
            raise ConnectorError("Trade Republic connection has no stored credentials")

    def fetch(self, since: date | None = None) -> SyncResult:
        since = since or (date.today() - timedelta(days=365))
        return asyncio.run(self._fetch_async(since))

    async def _fetch_async(self, since: date) -> SyncResult:
        api = _make_api(self.phone_no, self.pin)
        try:
            resumed = api.resume_websession()
        except Exception as exc:
            raise ConnectorError(f"Trade Republic session check failed: {exc}") from exc
        if not resumed:
            raise ConnectorError(
                "Trade Republic session expired; re-pair from the Accounts page"
            )

        try:
            portfolio = await self._fetch_portfolio(api)
            cash = await self._subscribe_once(api, api.cash())
            transactions = await self._fetch_timeline(api, since)
        finally:
            try:
                await api.close()
            except Exception:
                pass

        positions = []
        for pos in (portfolio or {}).get("positions", []):
            isin = pos.get("instrumentId") or pos.get("isin")
            qty = pos.get("netSize") or pos.get("quantity") or "0"
            if not isin:
                continue
            positions.append(
                NormalizedPosition(
                    isin=isin,
                    name=pos.get("name") or isin,
                    quantity=Decimal(str(qty)),
                    avg_cost=Decimal(str(pos["averageBuyIn"])) if pos.get("averageBuyIn") else None,
                    last_price=Decimal(str(pos["price"])) if pos.get("price") is not None else None,
                )
            )

        cash_amount = Decimal("0")
        cash_items = cash if isinstance(cash, list) else [cash] if cash else []
        for item in cash_items:
            amount = (item or {}).get("amount")
            if isinstance(amount, dict):
                cash_amount += Decimal(str(amount.get("value", 0)))
            elif amount is not None:
                cash_amount += Decimal(str(amount))

        account = NormalizedAccount(
            external_id="trade_republic",
            name="Trade Republic",
            kind=AccountKind.investment,
            currency="EUR",
            balance=cash_amount,
            transactions=transactions,
            positions=positions,
        )
        return SyncResult(accounts=[account])

    async def _fetch_portfolio(self, api) -> dict:
        """Fetch positions. Trade Republic now requires the securities account
        number (secAccNo) on the compactPortfolio topic; without it the answer
        is an empty list (pytr-org/pytr#246)."""
        payload = {"type": "compactPortfolio"}
        try:
            sec_acc_no = api.settings().get("securitiesAccountNumber")
            if sec_acc_no:
                payload["secAccNo"] = sec_acc_no
        except Exception as exc:
            logger.warning("could not read securities account number: %s", exc)
        portfolio = await self._subscribe_once(api, api.subscribe(payload)) or {}

        # compactPortfolio carries no names or prices; resolve both like the TR app:
        # instrument details for the name/exchange, then the ticker topic for the
        # broker's own price (covers unlisted products such as private equity funds).
        for pos in portfolio.get("positions", []):
            isin = pos.get("instrumentId")
            if not isin:
                continue
            exchange = "LSX"
            try:
                details = await self._subscribe_once(api, api.instrument_details(isin))
                pos["name"] = (details or {}).get("shortName") or (details or {}).get("name")
                exchange_ids = (details or {}).get("exchangeIds") or []
                if exchange_ids:
                    exchange = exchange_ids[0]
            except Exception:
                pass  # keep ISIN as display name
            try:
                ticker = await self._subscribe_once(api, api.ticker(isin, exchange=exchange))
                last = (ticker or {}).get("last") or {}
                if last.get("price") is not None:
                    pos["price"] = last["price"]
            except Exception:
                logger.info("no broker price for %s on %s", isin, exchange)
        return portfolio

    @staticmethod
    def _latest_subscription_id(api) -> str:
        return max(api.subscriptions.keys(), key=int)

    async def _subscribe_once(self, api, subscribe_coro) -> dict | list | None:
        """Subscribe to a topic, wait for its first payload, then unsubscribe."""
        await subscribe_coro
        target = self._latest_subscription_id(api)
        deadline = asyncio.get_event_loop().time() + SUBSCRIPTION_TIMEOUT
        while True:
            remaining = deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                raise ConnectorError("Trade Republic did not answer in time")
            try:
                sid, _sub, payload = await asyncio.wait_for(api.recv(), remaining)
            except asyncio.TimeoutError as exc:
                raise ConnectorError("Trade Republic did not answer in time") from exc
            if sid != target:
                continue  # stale delta from a previous topic
            try:
                await api.unsubscribe(sid)
            except Exception:
                pass
            return payload

    async def _fetch_timeline(self, api, since: date) -> list[NormalizedTransaction]:
        items: list[NormalizedTransaction] = []
        after: str | None = None
        for _ in range(TIMELINE_PAGE_CAP):
            try:
                response = await self._subscribe_once(api, api.timeline_transactions(after))
            except ConnectorError:
                break
            page_items = (response or {}).get("items", [])
            oldest: date | None = None
            for entry in page_items:
                parsed = self._map_timeline_item(entry)
                if parsed is None:
                    continue
                oldest = parsed.booking_date
                if parsed.booking_date >= since:
                    items.append(parsed)
            cursors = (response or {}).get("cursors") or {}
            after = cursors.get("after")
            if not after or (oldest is not None and oldest < since):
                break
        return items

    @staticmethod
    def _map_timeline_item(entry: dict) -> NormalizedTransaction | None:
        amount_obj = entry.get("amount")
        if isinstance(amount_obj, dict):
            value = amount_obj.get("value")
            currency = amount_obj.get("currency", "EUR")
        else:
            value, currency = amount_obj, "EUR"
        timestamp = entry.get("timestamp")
        if value is None or not timestamp:
            return None
        try:
            booking = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).date()
        except ValueError:
            return None
        # Skip card verification / zero-amount info events
        if Decimal(str(value)) == 0:
            return None
        title = entry.get("title") or ""
        subtitle = entry.get("subtitle") or ""
        return NormalizedTransaction(
            booking_date=booking,
            amount=Decimal(str(value)),
            currency=currency,
            description=" - ".join(p for p in (title, subtitle) if p) or "Trade Republic",
            external_id=entry.get("id"),
        )
