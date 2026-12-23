from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import AccountKind, CategoryKind, Provider, RuleMatchType


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: AccountKind
    currency: str = "EUR"
    current_balance: Decimal = Decimal("0")
    provider: Provider = Provider.manual
    # With a start date, current_balance is the value on that day (e.g. the purchase price).
    start_date: date | None = Field(None, ge=date(1950, 1, 1))
    yearly_rate_pct: Decimal | None = Field(None, ge=0, lt=100)
    monthly_payment: Decimal | None = Field(None, ge=0)

    # Savings that follow the transfers on a bank account (see app.services.savings).
    linked_account_id: int | None = None
    linked_texts: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _check_link(self):
        if (self.linked_account_id is None) != (not (self.linked_texts or "").strip()):
            raise ValueError("Choose the bank account and the transfers to follow")
        if self.linked_account_id is not None and self.kind != AccountKind.checking:
            raise ValueError("Only savings accounts can follow transfers")
        return self

    @model_validator(mode="after")
    def _check_schedule(self):
        if self.kind in (AccountKind.asset, AccountKind.liability) and self.current_balance < 0:
            raise ValueError("Enter the amount as a positive number")
        if self.start_date is None:
            if self.yearly_rate_pct or self.monthly_payment:
                raise ValueError("A date is needed to calculate the value over time")
            return self
        if self.kind not in (AccountKind.asset, AccountKind.liability):
            raise ValueError("Only belongings and debts can change value over time")
        if self.monthly_payment and self.kind != AccountKind.liability:
            raise ValueError("Only debts have a monthly payment")
        if self.start_date > date.today():
            raise ValueError("The date cannot be in the future")
        return self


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
    value_today: Decimal
    start_value: Decimal | None
    start_date: date | None
    yearly_rate_pct: Decimal | None
    monthly_payment: Decimal | None
    linked_account_id: int | None
    is_active: bool
    last_synced_at: datetime | None


class CategoryOut(BaseModel):
    id: int
    name: str
    icon: str | None
    kind: CategoryKind
    is_custom: bool


class CategoryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=40)
    icon: str | None = Field(None, max_length=16)
    kind: Literal[CategoryKind.expense, CategoryKind.income] = CategoryKind.expense


class CategoryUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=40)
    icon: str | None = Field(None, max_length=16)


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
    excluded_from_analytics: bool


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int


class TransactionUpdate(BaseModel):
    category_id: int | None = None
    is_internal_transfer: bool = False
    excluded_from_analytics: bool = False


class RuleIn(BaseModel):
    category_id: int
    pattern: str = Field(min_length=1, max_length=255)
    match_type: RuleMatchType = RuleMatchType.contains
    priority: int = 100
    outgoing_only: bool = False
    apply_to_existing: bool = True


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    pattern: str
    match_type: RuleMatchType
    priority: int
    outgoing_only: bool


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
