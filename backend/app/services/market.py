"""Market data via yfinance, with ISIN -> Yahoo ticker resolution."""

import logging
import re
from datetime import datetime
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Account, AccountKind, InstrumentMap, Position

logger = logging.getLogger(__name__)

_YAHOO_SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"


def resolve_isin(db: Session, isin: str) -> str | None:
    """Return the Yahoo ticker for an ISIN, resolving and caching on first use."""
    mapping = db.get(InstrumentMap, isin)
    if mapping and mapping.yahoo_ticker:
        return mapping.yahoo_ticker
    if mapping and not mapping.resolved_automatically:
        return None  # user explicitly cleared it

    ticker = _crypto_ticker(isin) or _search_yahoo(isin)
    db.merge(InstrumentMap(isin=isin, yahoo_ticker=ticker, resolved_automatically=True))
    db.commit()
    return ticker


def _crypto_ticker(isin: str) -> str | None:
    """Trade Republic crypto pseudo-ISINs look like XF000ETH0019 -> ETH-EUR on Yahoo."""
    m = re.fullmatch(r"XF000([A-Z]+)\d+", isin)
    return f"{m.group(1)}-EUR" if m else None


def _search_yahoo(isin: str) -> str | None:
    try:
        resp = httpx.get(
            _YAHOO_SEARCH,
            params={"q": isin, "quotesCount": 10, "newsCount": 0},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        resp.raise_for_status()
        quotes = resp.json().get("quotes", [])
        symbols = [q.get("symbol") for q in quotes if q.get("symbol")]
        if not symbols:
            return None
        # Prefer EUR-denominated listings (Borsa Italiana, Xetra, ...) so portfolio
        # totals stay in EUR; Yahoo search alone often ranks LSE USD lines first.
        preferred_suffixes = (".MI", ".DE", ".F", ".AS", ".PA")
        candidates = sorted(
            symbols, key=lambda s: 0 if s.endswith(preferred_suffixes) else 1
        )
        import yfinance as yf

        for symbol in candidates[:4]:
            try:
                if yf.Ticker(symbol).fast_info.currency == "EUR":
                    return symbol
            except Exception:
                continue
        return candidates[0]
    except Exception as exc:  # network failures must not break the app
        logger.warning("ISIN lookup failed for %s: %s", isin, exc)
        return None


def fetch_quotes(tickers: list[str]) -> dict[str, Decimal]:
    """Latest prices keyed by ticker. Best-effort: missing tickers are omitted."""
    if not tickers:
        return {}
    import yfinance as yf  # imported lazily: heavy dependency

    prices: dict[str, Decimal] = {}
    for ticker in set(tickers):
        try:
            info = yf.Ticker(ticker).fast_info
            if info.currency and info.currency != "EUR":
                # Every total is in euros, so another currency would give a wrong value.
                logger.warning("skipping %s: quoted in %s", ticker, info.currency)
                continue
            price = info.last_price
            if price:
                prices[ticker] = Decimal(str(round(price, 4)))
        except Exception as exc:
            logger.warning("quote fetch failed for %s: %s", ticker, exc)
    return prices


def refresh_position_prices(db: Session) -> int:
    """Update last_price on all positions from Yahoo. Returns count updated."""
    positions = db.scalars(
        select(Position).join(Account).where(Account.kind == AccountKind.investment)
    ).all()
    ticker_by_isin = {p.isin: resolve_isin(db, p.isin) for p in positions}
    quotes = fetch_quotes([t for t in ticker_by_isin.values() if t])

    updated = 0
    now = datetime.utcnow()
    for pos in positions:
        ticker = ticker_by_isin.get(pos.isin)
        if ticker and ticker in quotes:
            pos.last_price = quotes[ticker]
            pos.last_price_at = now
            updated += 1
    db.commit()
    return updated
