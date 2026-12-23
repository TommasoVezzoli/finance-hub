"""Scalable Capital connector: runs Scalable's official command-line program.

https://github.com/ScalableCapital/scalable-cli keeps its own login (in the Windows
Credential Manager), so no credentials pass through this app. You log in once in a
terminal; Scalable ends that session after 7 days, or after 24 hours without a request.

Only the four read commands below are ever run. Log in with `--local-read-only`, so the
program itself also refuses to trade.
"""

import json
import logging
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.config import BASE_DIR, settings
from app.connectors.base import (
    Connector,
    ConnectorError,
    ConsentExpiredError,
    NormalizedAccount,
    NormalizedPosition,
    RateLimitedError,
    SyncResult,
)
from app.db.models import AccountKind

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 60
PORTFOLIOS = ("broker", "portfolios")
HOLDINGS = ("broker", "holdings")
CASH = ("broker", "cash-breakdown")
OVERNIGHT = ("overnight",)

_LOGIN_NEEDED = {"no_session", "refresh_relogin_required", "session_changed"}


class ScalableError(ConnectorError):
    def __init__(self, code: str | None, message: str | None):
        super().__init__(f"Scalable: {message or code or 'unknown error'}")
        self.code = code


def program_path() -> Path:
    return BASE_DIR / settings.scalable_cli_path  # absolute paths win


def _run(command: tuple[str, ...], portfolio_id: str | None = None) -> dict:
    program = program_path()
    if not program.exists():
        raise ConnectorError(f"Scalable's program is not installed yet (looked in {program})")
    args = [str(program), *command, "--json"]
    if portfolio_id:
        args.append(f"--portfolio-id={portfolio_id}")
    try:
        done = subprocess.run(
            args,
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ConnectorError("Scalable did not answer in time; try again later") from exc
    except OSError as exc:  # includes Windows refusing to start the program
        raise ConnectorError(f"Windows could not start Scalable's program: {exc}") from exc
    try:
        # Parse amounts as Decimal: they are money.
        answer = json.loads(done.stdout, parse_float=Decimal)
    except ValueError as exc:
        raise ConnectorError("Scalable's program gave an answer this app does not know") from exc

    if answer.get("ok"):
        return answer.get("data") or {}
    error = answer.get("error") or {}
    code = error.get("code")
    if code in _LOGIN_NEEDED:
        raise ConsentExpiredError("You need to log in to Scalable in a terminal, then try again")
    if code == "rate_limited":
        raise RateLimitedError("Scalable asks to wait before syncing again")
    raise ScalableError(code, error.get("message"))


def _decimal(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _position(item: dict) -> NormalizedPosition:
    quantity = _decimal(item.get("quantity"))
    if quantity is None or not item.get("isin"):
        # Leaving it out would look like a sale.
        raise ConnectorError("Scalable did not report all holdings; try again later")
    valuation = _decimal(item.get("valuation"))
    currency = item.get("valuation_currency") or "EUR"
    price = valuation / quantity if valuation and quantity and currency == "EUR" else None
    if price is None and item.get("quote_currency") == "EUR":
        price = _decimal(item.get("quote_mid_price"))
    return NormalizedPosition(
        isin=item["isin"],
        name=item.get("name") or item["isin"],
        quantity=quantity,
        avg_cost=_decimal(item.get("fifo_price")),
        last_price=price,
    )


def _positions(holdings: dict) -> list[NormalizedPosition]:
    positions = {p.isin: p for p in map(_position, holdings.get("items") or [])}
    for coin in holdings.get("crypto_items") or []:
        # Crypto is held through exchange-traded products, reported without a value.
        for product in coin.get("etp_positions") or []:
            quantity = _decimal((product.get("position") or {}).get("filled"))
            isin = product.get("isin")
            if isin and quantity and isin not in positions:
                positions[isin] = NormalizedPosition(
                    isin=isin, name=product.get("name") or coin.get("name") or isin, quantity=quantity
                )
    return [p for p in positions.values() if p.quantity > 0]


def _overnight_savings() -> list[NormalizedAccount]:
    """The overnight savings account, which Scalable keeps apart from the broker portfolio."""
    try:
        savings = _run(OVERNIGHT)
    except ScalableError as exc:
        if exc.code != "overnight_selection_required":
            raise
        if "multiple" in str(exc):
            # Skipping them silently would understate what you own.
            raise ConnectorError(
                "You have several overnight accounts at Scalable, which is not supported yet"
            ) from exc
        return []  # no such account
    return [
        NormalizedAccount(
            external_id=f"overnight:{savings['savings_account_id']}",
            name="Scalable savings",
            kind=AccountKind.checking,
            currency="EUR",
            balance=_decimal((savings.get("result") or {}).get("balance")),
        )
    ]


class ScalableConnector(Connector):
    def fetch(self, since: date | None = None) -> SyncResult:
        portfolios = _run(PORTFOLIOS).get("portfolios") or []
        if not portfolios:
            raise ConnectorError("Scalable reported no broker portfolio for this login")
        accounts = []
        for number, portfolio in enumerate(portfolios, start=1):
            portfolio_id = portfolio["portfolio_id"]
            accounts.append(
                NormalizedAccount(
                    external_id=portfolio_id,
                    name="Scalable Capital" if number == 1 else f"Scalable Capital {number}",
                    kind=AccountKind.investment,
                    currency="EUR",
                    # None when Scalable has no figure right now, which is not the same as zero.
                    balance=_decimal(_run(CASH, portfolio_id).get("cash_balance")),
                    positions=_positions(_run(HOLDINGS, portfolio_id)),
                )
            )
        return SyncResult(accounts=accounts + _overnight_savings())
