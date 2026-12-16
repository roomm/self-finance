"""Enable Banking implementation of the `BankGateway` port."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

from bank_poc.application.ports.bank_gateway import (
    AuthorizedAccount,
    AuthorizedSession,
    BankInfo,
)
from bank_poc.domain.banking import BankTransactionRecord
from bank_poc.infrastructure.enable_banking.client import EnableBankingClient
from bank_poc.infrastructure.enable_banking.schemas import (
    AuthorizeSessionResponse,
    BankTransaction,
)


def parse_transaction(raw: dict[str, Any]) -> BankTransactionRecord:
    """Normalize a raw Enable Banking transaction (the raw data is kept)."""
    tx = BankTransaction.model_validate(raw)
    balance = tx.balance_after_transaction
    return BankTransactionRecord(
        entry_reference=tx.entry_reference,
        bank_status=tx.status,
        amount=tx.signed_amount,
        currency=tx.transaction_amount.currency,
        booking_date=tx.booking_date,
        value_date=tx.value_date,
        transaction_date=tx.transaction_date,
        balance_after=balance.amount if balance else None,
        description=tx.description,
        counterparty=tx.counterparty,
        own_iban=tx.own_iban,
        raw=raw,
    )


def parse_authorized_session(data: AuthorizeSessionResponse) -> AuthorizedSession:
    return AuthorizedSession(
        session_id=data.session_id,
        aspsp_name=data.aspsp.name,
        aspsp_country=data.aspsp.country,
        valid_until=data.access.valid_until,
        accounts=tuple(
            AuthorizedAccount(
                uid=account.uid,
                identification_hash=account.identification_hash,
                currency=account.currency,
                iban=account.account_id.iban if account.account_id else None,
                name=account.name,
                product=account.product,
                cash_account_type=account.cash_account_type,
            )
            for account in data.accounts
        ),
    )


class EnableBankingGateway:
    def __init__(self, client: EnableBankingClient) -> None:
        self._client = client

    def close(self) -> None:
        self._client.close()

    def list_banks(self, country: str) -> list[BankInfo]:
        return [
            BankInfo(
                name=aspsp.name,
                country=aspsp.country,
                maximum_consent_validity=aspsp.maximum_consent_validity,
            )
            for aspsp in self._client.get_aspsps(country)
        ]

    def start_authorization(
        self,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        state: str,
        redirect_url: str,
    ) -> str:
        response = self._client.start_authorization(
            aspsp_name=aspsp_name,
            aspsp_country=aspsp_country,
            valid_until=valid_until,
            state=state,
            redirect_url=redirect_url,
        )
        return response.url

    def create_session(self, code: str) -> AuthorizedSession:
        return parse_authorized_session(self._client.create_session(code))

    def iter_transactions(
        self, account_uid: str, *, date_from: date | None = None
    ) -> Iterator[BankTransactionRecord]:
        for raw in self._client.iter_transactions(account_uid, date_from=date_from):
            yield parse_transaction(raw)
