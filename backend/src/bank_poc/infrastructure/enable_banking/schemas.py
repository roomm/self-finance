"""Typed subset of the Enable Banking API responses used by the app."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EBModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Aspsp(EBModel):
    name: str
    country: str
    # Seconds
    maximum_consent_validity: int | None = None


class StartAuthorizationResponse(EBModel):
    url: str
    authorization_id: str


class AccountIdentification(EBModel):
    iban: str | None = None


class AccountResource(EBModel):
    uid: str
    identification_hash: str
    account_id: AccountIdentification | None = None
    name: str | None = None
    product: str | None = None
    cash_account_type: str | None = None
    currency: str


class Access(EBModel):
    valid_until: datetime


class SessionAspsp(EBModel):
    name: str
    country: str


class AuthorizeSessionResponse(EBModel):
    session_id: str
    accounts: list[AccountResource]
    aspsp: SessionAspsp
    access: Access


class SessionStatus(StrEnum):
    AUTHORIZED = "AUTHORIZED"
    CANCELLED = "CANCELLED"
    CLOSED = "CLOSED"
    EXPIRED = "EXPIRED"
    INVALID = "INVALID"
    PENDING_AUTHORIZATION = "PENDING_AUTHORIZATION"
    RETURNED_FROM_BANK = "RETURNED_FROM_BANK"
    REVOKED = "REVOKED"


class SessionInfo(EBModel):
    status: SessionStatus
    accounts: list[str] = Field(default_factory=list)
    access: Access


class TransactionsPage(EBModel):
    transactions: list[dict[str, Any]] = Field(default_factory=list)
    continuation_key: str | None = None


class Amount(EBModel):
    amount: Decimal
    currency: str


class Party(EBModel):
    name: str | None = None


class AccountRef(EBModel):
    iban: str | None = None


class BankTransaction(EBModel):
    entry_reference: str | None = None
    status: str
    credit_debit_indicator: str
    transaction_amount: Amount
    balance_after_transaction: Amount | None = None
    booking_date: date | None = None
    value_date: date | None = None
    transaction_date: date | None = None
    remittance_information: list[str] = Field(default_factory=list)
    creditor: Party | None = None
    debtor: Party | None = None
    creditor_account: AccountRef | None = None
    debtor_account: AccountRef | None = None

    @field_validator("remittance_information", mode="before")
    @classmethod
    def _none_to_list(cls, value: object) -> object:
        return [] if value is None else value

    @property
    def is_debit(self) -> bool:
        return self.credit_debit_indicator == "DBIT"

    @property
    def signed_amount(self) -> Decimal:
        amount = abs(self.transaction_amount.amount)
        return -amount if self.is_debit else amount

    @property
    def description(self) -> str:
        return " ".join(line.strip() for line in self.remittance_information).strip()

    @property
    def counterparty(self) -> str | None:
        party = self.creditor if self.is_debit else self.debtor
        return party.name if party else None

    @property
    def own_iban(self) -> str | None:
        """IBAN of the account the transaction belongs to, when reported."""
        own = self.debtor_account if self.is_debit else self.creditor_account
        return own.iban if own else None
