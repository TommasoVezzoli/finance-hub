from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import AccountKind, CategoryKind, Provider, RuleMatchType


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: AccountKind
    currency: str = "EUR"
    current_balance: Decimal = Decimal("0")
    provider: Provider = Provider.manual


class AccountUpdate(BaseModel):
    name: str | None = None
    current_balance: Decimal | None = None
    is_active: bool | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    connection_id: int | None
    provider: Provider
    name: str
    kind: AccountKind
    currency: str
    current_balance: Decimal
    is_active: bool
    last_synced_at: datetime | None


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    icon: str | None
    kind: CategoryKind


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    booking_date: date
    amount: Decimal
    currency: str
    description: str
    counterparty: str | None
    category_id: int | None
    is_internal_transfer: bool


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int


class TransactionUpdate(BaseModel):
    category_id: int | None = None
    is_internal_transfer: bool | None = None


class RuleIn(BaseModel):
    category_id: int
    pattern: str = Field(min_length=1, max_length=255)
    match_type: RuleMatchType = RuleMatchType.contains
    priority: int = 100
    apply_to_existing: bool = True


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    pattern: str
    match_type: RuleMatchType
    priority: int


class ManualTransactionIn(BaseModel):
    account_id: int
    booking_date: date
    amount: Decimal
    description: str
    counterparty: str | None = None
    category_id: int | None = None


class ImportCommitResult(BaseModel):
    parsed: int
    imported: int
    skipped_duplicates: int


class EBStartAuthIn(BaseModel):
    aspsp_name: str
    aspsp_country: str = "IT"


class TRPairStartIn(BaseModel):
    phone_no: str
    pin: str


class TRPairCompleteIn(BaseModel):
    connection_id: int
    code: str


class InstrumentMapIn(BaseModel):
    yahoo_ticker: str | None
