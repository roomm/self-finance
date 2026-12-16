from datetime import date
from decimal import Decimal

from bank_poc.domain.banking import TransactionStatus
from bank_poc.infrastructure.enable_banking.client import EnableBankingClient
from bank_poc.infrastructure.enable_banking.gateway import (
    EnableBankingGateway,
    parse_authorized_session,
    parse_transaction,
)
from bank_poc.infrastructure.enable_banking.schemas import AuthorizeSessionResponse
from tests.fake_bank import IBAN_MAIN, IBAN_SAVINGS, FakeBank, make_tx, session_payload


def test_parse_transaction() -> None:
    raw = make_tx("1", "12.50") | {
        "balance_after_transaction": {"amount": "87.50", "currency": "EUR"}
    }

    record = parse_transaction(raw)

    assert record.entry_reference == "1"
    assert record.amount == Decimal("-12.50")
    assert record.status == TransactionStatus.BOOKED
    assert record.booking_date == date(2026, 12, 1)
    assert record.balance_after == Decimal("87.50")
    assert (record.description, record.counterparty) == ("Movimiento 1", "MERCADONA")
    assert record.own_iban == IBAN_MAIN
    assert record.raw is raw


def test_parse_credit_transaction() -> None:
    record = parse_transaction(make_tx("2", "100.00", indicator="CRDT"))

    assert record.amount == Decimal("100.00")
    assert record.balance_after is None


def test_parse_authorized_session() -> None:
    session = parse_authorized_session(
        AuthorizeSessionResponse.model_validate(session_payload())
    )

    assert (session.session_id, session.aspsp_name) == ("session-1", "Banco Sabadell")
    assert [(a.uid, a.iban) for a in session.accounts] == [
        ("uid-main", IBAN_MAIN),
        ("uid-savings", IBAN_SAVINGS),
    ]
    assert session.accounts[1].product is None


def test_gateway_operations(
    bank_client: EnableBankingClient, fake_bank: FakeBank
) -> None:
    gateway = EnableBankingGateway(bank_client)
    fake_bank.pages["uid-main"] = [[make_tx("1", "1.00")], [make_tx("2", "2.00")]]

    banks = gateway.list_banks("ES")
    records = list(gateway.iter_transactions("uid-main", date_from=date(2026, 1, 1)))
    session = gateway.create_session("code")

    assert banks[0].maximum_consent_validity == 15552000
    assert banks[1].maximum_consent_validity is None
    assert [r.entry_reference for r in records] == ["1", "2"]
    assert session.accounts[0].identification_hash == "hash-main"
