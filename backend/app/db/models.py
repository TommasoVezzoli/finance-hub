import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Provider(str, enum.Enum):
    unicredit = "unicredit"
    hype = "hype"
    trade_republic = "trade_republic"
    scalable = "scalable"
    paypal = "paypal"
    enablebanking = "enablebanking"
    manual = "manual"


class AccountKind(str, enum.Enum):
    checking = "checking"
    card = "card"
    investment = "investment"
    wallet = "wallet"
    liability = "liability"
    asset = "asset"  # belongings: car, bike, watch, property


class TransactionSource(str, enum.Enum):
    api = "api"
    csv = "csv"
    manual = "manual"


class ConnectionStatus(str, enum.Enum):
    pending = "pending"
    active = "active"
    error = "error"
    expired = "expired"


class Connection(Base):
    __tablename__ = "connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[Provider] = mapped_column(Enum(Provider))
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[ConnectionStatus] = mapped_column(
        Enum(ConnectionStatus), default=ConnectionStatus.pending
    )
    # Fernet-encrypted JSON blob: tokens, session ids, credentials.
    encrypted_data: Mapped[str | None] = mapped_column(Text)
    consent_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    accounts: Mapped[list["Account"]] = relationship(back_populates="connection")


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    connection_id: Mapped[int | None] = mapped_column(ForeignKey("connections.id"))
    provider: Mapped[Provider] = mapped_column(Enum(Provider), default=Provider.manual)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[AccountKind] = mapped_column(Enum(AccountKind))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    current_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    external_id: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Optional schedule for belongings and debts whose value changes by itself.
    # The rate is the yearly loss of value for an asset, the yearly interest for a debt.
    start_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    start_date: Mapped[date | None] = mapped_column(Date)
    yearly_rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    monthly_payment: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    # Savings the bank does not share: follow the transfers seen on another account whose
    # text starts with one of linked_texts (one per line). See app.services.savings.
    linked_account_id: Mapped[int | None] = mapped_column()
    linked_texts: Mapped[str | None] = mapped_column(Text)
    linked_base: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    linked_date: Mapped[date | None] = mapped_column(Date)
    linked_after_tx: Mapped[int | None] = mapped_column()
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    connection: Mapped[Connection | None] = relationship(back_populates="accounts")
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    positions: Mapped[list["Position"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    snapshots: Mapped[list["BalanceSnapshot"]] = relationship(
        cascade="all, delete-orphan"
    )

    def scheduled_value(self, on: date) -> Decimal | None:
        """Value on a day according to the schedule; None without one or before it starts."""
        if self.start_date is None or self.start_value is None or on < self.start_date:
            return None
        value = Decimal(self.start_value)
        rate = Decimal(self.yearly_rate_pct or 0) / 100
        if self.kind == AccountKind.asset:
            years = Decimal((on - self.start_date).days) / Decimal("365.25")
            value *= (1 - rate) ** years
        else:
            payment = Decimal(self.monthly_payment or 0)
            months = (on.year - self.start_date.year) * 12 + on.month - self.start_date.month
            if on.day < self.start_date.day:
                months -= 1
            for _ in range(months):
                value += value * rate / 12 - payment
                if value <= 0:
                    return Decimal("0")
        return value.quantize(Decimal("0.01"))

    @property
    def value_today(self) -> Decimal:
        scheduled = self.scheduled_value(date.today())
        return scheduled if scheduled is not None else Decimal(self.current_balance or 0)


class CategoryKind(str, enum.Enum):
    expense = "expense"
    income = "income"
    transfer = "transfer"


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    icon: Mapped[str | None] = mapped_column(String(16))
    kind: Mapped[CategoryKind] = mapped_column(Enum(CategoryKind), default=CategoryKind.expense)

    rules: Mapped[list["CategoryRule"]] = relationship(
        back_populates="category", cascade="all, delete-orphan"
    )


class RuleMatchType(str, enum.Enum):
    contains = "contains"
    regex = "regex"


class CategoryRule(Base):
    __tablename__ = "category_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    # Matched case-insensitively against description and counterparty.
    pattern: Mapped[str] = mapped_column(String(255))
    match_type: Mapped[RuleMatchType] = mapped_column(
        Enum(RuleMatchType), default=RuleMatchType.contains
    )
    priority: Mapped[int] = mapped_column(default=100)
    # Only for money going out: on incoming money the counterparty may be you.
    outgoing_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    category: Mapped[Category] = relationship(back_populates="rules")


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("dedup_hash", name="uq_transactions_dedup_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    booking_date: Mapped[date] = mapped_column(Date, index=True)
    # Signed amount in account currency: negative = money out.
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    description: Mapped[str] = mapped_column(Text, default="")
    counterparty: Mapped[str | None] = mapped_column(String(255))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"), index=True)
    source: Mapped[TransactionSource] = mapped_column(Enum(TransactionSource))
    external_id: Mapped[str | None] = mapped_column(String(255))
    dedup_hash: Mapped[str] = mapped_column(String(64))
    is_internal_transfer: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set once you decide yourself, so automatic detection leaves the row alone.
    transfer_set_by_user: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    excluded_from_analytics: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    account: Mapped[Account] = relationship(back_populates="transactions")
    category: Mapped[Category | None] = relationship()


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (UniqueConstraint("account_id", "isin", name="uq_positions_account_isin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    isin: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    avg_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    last_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    last_price_at: Mapped[datetime | None] = mapped_column(DateTime)

    account: Mapped[Account] = relationship(back_populates="positions")


class InstrumentMap(Base):
    __tablename__ = "instrument_map"

    isin: Mapped[str] = mapped_column(String(12), primary_key=True)
    yahoo_ticker: Mapped[str | None] = mapped_column(String(32))
    resolved_automatically: Mapped[bool] = mapped_column(Boolean, default=True)


class AdvisorMessage(Base):
    """Chat history for the AI advisor, so conversations survive restarts."""

    __tablename__ = "advisor_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(36), index=True)
    role: Mapped[str] = mapped_column(String(16))  # system | user | assistant | tool
    content: Mapped[str] = mapped_column(Text, default="")
    # Provider-agnostic tool metadata: assistant tool_calls or a tool result's call id.
    tool_payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BalanceSnapshot(Base):
    __tablename__ = "balance_snapshots"
    __table_args__ = (UniqueConstraint("account_id", "date", name="uq_snapshot_account_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    date: Mapped[date] = mapped_column(Date, index=True)
    balance: Mapped[Decimal] = mapped_column(Numeric(14, 2))
