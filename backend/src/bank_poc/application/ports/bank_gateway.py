"""Interface to the bank data provider (PSD2 aggregator)."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from bank_poc.domain.banking import BankTransactionRecord


class BankGatewayError(Exception):
    """The bank provider failed or rejected the request."""

    @property
    def consent_lost(self) -> bool:
        """The consent is no longer usable and must be re-authorized."""
        return False

    @property
    def consent_revoked(self) -> bool:
        """The user (or the bank) revoked the consent."""
        return False


@dataclass(frozen=True)
class BankInfo:
    name: str
    country: str
    # Seconds
    maximum_consent_validity: int | None


@dataclass(frozen=True)
class AuthorizedAccount:
    uid: str
    identification_hash: str
    currency: str
    iban: str | None
    name: str | None
    product: str | None
    cash_account_type: str | None


@dataclass(frozen=True)
class AuthorizedSession:
    session_id: str
    aspsp_name: str
    aspsp_country: str
    valid_until: datetime
    accounts: tuple[AuthorizedAccount, ...]


class BankGateway(Protocol):
    def list_banks(self, country: str) -> list[BankInfo]: ...

    def start_authorization(
        self,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        state: str,
        redirect_url: str,
    ) -> str:
        """Start a consent and return the bank URL the user must visit."""
        ...

    def create_session(self, code: str) -> AuthorizedSession:
        """Exchange the callback code for an authorized session."""
        ...

    def iter_transactions(
        self, account_uid: str, *, date_from: date | None = None
    ) -> Iterator[BankTransactionRecord]:
        """All transactions since `date_from` (full history when `None`)."""
        ...
