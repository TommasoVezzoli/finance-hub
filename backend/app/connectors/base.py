"""Connector interface.

Each connector syncs one Connection: balances, transactions and (for brokers)
positions. Implementations normalize provider data; persistence, dedup and
categorization are handled by app.services.sync / app.services.ingest.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.db.models import AccountKind
from app.services.ingest import NormalizedTransaction


@dataclass
class NormalizedAccount:
    external_id: str
    name: str
    kind: AccountKind
    currency: str
    balance: Decimal | None  # None: unknown right now, keep the last one
    transactions: list[NormalizedTransaction] = field(default_factory=list)
    positions: list["NormalizedPosition"] = field(default_factory=list)


@dataclass
class NormalizedPosition:
    isin: str
    name: str
    quantity: Decimal
    avg_cost: Decimal | None = None
    # Price provided by the broker itself (e.g. unlisted funds market data can't price)
    last_price: Decimal | None = None


@dataclass
class SyncResult:
    accounts: list[NormalizedAccount]
    consent_expires_at: datetime | None = None
    # Set when the connector learned something worth storing on the connection.
    connection_data: dict | None = None


class Connector(ABC):
    """Stateful per-connection client. Construct with the connection's decrypted data."""

    @abstractmethod
    def fetch(self, since: date | None = None) -> SyncResult:
        """Fetch balances, transactions since `since`, and positions if applicable."""


class ConnectorError(RuntimeError):
    pass


class ConsentExpiredError(ConnectorError):
    pass


class RateLimitedError(ConnectorError):
    """The bank's PSD2 access limit (~4 unattended syncs/day) was hit; data is unchanged."""
