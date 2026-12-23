"""Sync orchestration: run connectors, upsert accounts/positions, ingest transactions."""

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import (
    Connector,
    ConsentExpiredError,
    NormalizedAccount,
    RateLimitedError,
)
from app.db.models import (
    Account,
    Connection,
    ConnectionStatus,
    Position,
    Provider,
    TransactionSource,
)
from app.services import networth
from app.services.crypto import decrypt_dict, encrypt_dict
from app.services.ingest import ingest_transactions
from app.services.savings import update_linked_accounts
from app.services.transfers import flag_payments_to_self

logger = logging.getLogger(__name__)

# How far back to look on incremental syncs (overlap is safe thanks to dedup).
INCREMENTAL_OVERLAP_DAYS = 14


def _build_connector(connection: Connection) -> Connector:
    data = decrypt_dict(connection.encrypted_data) if connection.encrypted_data else {}
    if connection.provider == Provider.trade_republic:
        from app.connectors.traderepublic import TradeRepublicConnector

        return TradeRepublicConnector(data)
    if connection.provider == Provider.scalable:
        from app.connectors.scalable import ScalableConnector

        return ScalableConnector()
    from app.connectors.enablebanking import EnableBankingConnector

    data.setdefault("aspsp_name", connection.name)
    return EnableBankingConnector(data)


def _upsert_account(db: Session, connection: Connection, data: NormalizedAccount) -> Account:
    account = db.scalars(
        select(Account).where(
            Account.connection_id == connection.id, Account.external_id == data.external_id
        )
    ).first()
    if account is None:
        account = Account(
            connection_id=connection.id,
            provider=connection.provider,
            name=data.name,
            kind=data.kind,
            currency=data.currency,
            external_id=data.external_id,
        )
        db.add(account)
        db.flush()
    if data.balance is not None:
        account.current_balance = data.balance
    account.last_synced_at = datetime.utcnow()
    return account


def _sync_positions(db: Session, account: Account, normalized: NormalizedAccount) -> None:
    existing = {p.isin: p for p in account.positions}
    seen = set()
    for pos in normalized.positions:
        seen.add(pos.isin)
        row = existing.get(pos.isin)
        if row is None:
            row = Position(account_id=account.id, isin=pos.isin, name=pos.name, quantity=pos.quantity)
            db.add(row)
        row.quantity = pos.quantity
        if pos.avg_cost is not None:
            row.avg_cost = pos.avg_cost
        if pos.name and pos.name != pos.isin:
            row.name = pos.name
        if pos.last_price is not None:
            row.last_price = pos.last_price
            row.last_price_at = datetime.utcnow()
    for isin, row in existing.items():
        if isin not in seen:
            row.quantity = Decimal("0")  # sold; keep history but zero it out


def _holder_names(db: Session) -> set[str]:
    """Names on your connected bank accounts."""
    names = set()
    for connection in db.scalars(select(Connection).where(Connection.encrypted_data.is_not(None))):
        for account in decrypt_dict(connection.encrypted_data).get("accounts") or []:
            if account.get("holder"):
                names.add(account["holder"])
    return names


def sync_connection(db: Session, connection: Connection) -> dict:
    """Sync one connection. Returns a per-account stats dict."""
    try:
        connector = _build_connector(connection)
        last_sync = min(
            (a.last_synced_at for a in connection.accounts if a.last_synced_at),
            default=None,
        )
        since = (
            (last_sync - timedelta(days=INCREMENTAL_OVERLAP_DAYS)).date()
            if last_sync
            else None
        )
        result = connector.fetch(since=since)
    except ConsentExpiredError as exc:
        connection.status = ConnectionStatus.expired
        connection.last_error = str(exc)
        db.commit()
        raise
    except RateLimitedError as exc:
        # Not a failure: data is just stale until the bank's daily window resets.
        connection.last_error = str(exc)
        db.commit()
        raise
    except Exception as exc:
        connection.status = ConnectionStatus.error
        connection.last_error = str(exc)
        db.commit()
        raise

    if result.connection_data is not None:
        connection.encrypted_data = encrypt_dict(result.connection_data)

    stats = {}
    for normalized in result.accounts:
        account = _upsert_account(db, connection, normalized)
        _sync_positions(db, account, normalized)
        inserted = ingest_transactions(
            db, account, normalized.transactions, TransactionSource.api
        )
        stats[account.name] = {"new_transactions": len(inserted)}
    flag_payments_to_self(db, _holder_names(db))
    update_linked_accounts(db)

    connection.status = ConnectionStatus.active
    connection.last_error = None
    if result.consent_expires_at:
        connection.consent_expires_at = result.consent_expires_at
    db.commit()
    networth.take_snapshots(db)
    return stats


def sync_all(db: Session) -> dict:
    """Sync every active connection; collect errors instead of failing the batch."""
    connections = db.scalars(
        select(Connection).where(Connection.status != ConnectionStatus.pending)
    ).all()
    results: dict = {}
    for connection in connections:
        try:
            results[connection.name] = sync_connection(db, connection)
        except Exception as exc:
            logger.exception("sync failed for %s", connection.name)
            results[connection.name] = {"error": str(exc)}
    networth.take_snapshots(db)
    return results
