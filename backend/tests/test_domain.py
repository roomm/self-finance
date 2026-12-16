from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from bank_poc.domain.banking import (
    AUTH_REQUEST_TTL,
    CONSENT_MARGIN,
    COUNTERPARTY_MAX_LENGTH,
    DEFAULT_CONSENT,
    MAX_CONSENT,
    SYNC_ERROR_MAX_LENGTH,
    BankAuthRequest,
    BankSession,
    BankSessionStatus,
    SyncRun,
    SyncStatus,
    Transaction,
    TransactionStatus,
    consent_valid_until,
    dedup_hash,
    mask_iban,
    needs_catch_up,
    sync_date_from,
)
from bank_poc.domain.errors import AuthorizationError, ConsentRequiredError
from bank_poc.infrastructure.enable_banking.gateway import parse_transaction
from tests.fake_bank import make_tx
from tests.fakes import NOW, make_record


def bank_session(
    *,
    valid_until: datetime | None = None,
    status: BankSessionStatus = BankSessionStatus.ACTIVE,
) -> BankSession:
    return BankSession(
        "s-1", "Banco Sabadell", "ES", valid_until or NOW + timedelta(days=30), status
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            make_tx("1", "12.50"),
            "080c05c88e66dec60f2305e604b8b71b168faae5bae58685e0d52b80ec8de21a",
        ),
        (
            make_tx(None, "4.00"),
            "fb218668b4b94008a49d9d082f6ce7a59308670675627768fc2100fb99cc5296",
        ),
        (
            make_tx(None, "4.00", indicator="CRDT", booking_date=None)
            | {"balance_after_transaction": {"amount": "100.00", "currency": "EUR"}},
            "4f026be6c03efafb3ae749a35c03705f1134bec84dc11c23cb056a2b14c2ff02",
        ),
    ],
)
def test_dedup_hash_is_compatible_with_stored_transactions(
    raw: dict[str, object], expected: str
) -> None:
    assert dedup_hash("hash-main", parse_transaction(raw)) == expected


def test_dedup_hash_without_entry_reference_is_stable() -> None:
    record = make_record(None, "4.00")

    assert dedup_hash("h", record) == dedup_hash("h", make_record(None, "4.00"))
    assert dedup_hash("h", record) != dedup_hash("h", make_record(None, "4.01"))
    assert dedup_hash("h", record) != dedup_hash("other", record)


@pytest.mark.parametrize(
    ("maximum", "expected"),
    [
        (None, DEFAULT_CONSENT),
        (3600, timedelta(hours=1)),
        (365 * 24 * 3600, MAX_CONSENT),
    ],
)
def test_consent_validity_is_capped(maximum: int | None, expected: timedelta) -> None:
    assert consent_valid_until(NOW, maximum) == NOW + expected - CONSENT_MARGIN


def test_authorized_session_in_the_past_is_expired() -> None:
    expired = BankSession.authorized(
        "s",
        aspsp_name="B",
        aspsp_country="ES",
        valid_until=NOW - timedelta(seconds=1),
        now=NOW,
    )

    assert expired.status == BankSessionStatus.EXPIRED


def test_consent_usability() -> None:
    session = bank_session()
    assert session.is_usable(NOW)
    assert session.days_left(NOW) == 30
    session.ensure_usable(NOW)

    outdated = bank_session(valid_until=NOW - timedelta(minutes=1))
    assert outdated.effective_status(NOW) == BankSessionStatus.EXPIRED
    assert outdated.days_left(NOW) == 0
    with pytest.raises(ConsentRequiredError, match="expired"):
        outdated.ensure_usable(NOW)
    assert outdated.status == BankSessionStatus.EXPIRED

    revoked = bank_session(status=BankSessionStatus.REVOKED)
    assert not revoked.is_usable(NOW)
    with pytest.raises(ConsentRequiredError):
        revoked.ensure_usable(NOW)
    assert revoked.status == BankSessionStatus.REVOKED


@pytest.mark.parametrize(
    ("revoked", "expected"),
    [(True, BankSessionStatus.REVOKED), (False, BankSessionStatus.EXPIRED)],
)
def test_invalidate_consent(revoked: bool, expected: BankSessionStatus) -> None:
    session = bank_session()
    session.invalidate(revoked=revoked)
    assert session.status == expected


def test_auth_request_can_only_be_consumed_once() -> None:
    request = BankAuthRequest.new(aspsp_name="B", aspsp_country="ES", now=NOW)
    assert len(request.state) >= 32

    request.consume(NOW)

    assert request.consumed_at == NOW
    with pytest.raises(AuthorizationError) as exc_info:
        request.consume(NOW)
    assert exc_info.value.reason == "invalid_state"


def test_auth_request_expires() -> None:
    request = BankAuthRequest.new(aspsp_name="B", aspsp_country="ES", now=NOW)

    with pytest.raises(AuthorizationError) as exc_info:
        request.consume(NOW + AUTH_REQUEST_TTL + timedelta(seconds=1))
    assert exc_info.value.reason == "expired_state"
    assert request.consumed_at is None


def test_transaction_from_record_and_update() -> None:
    record = make_record("1", "-9.99", status="PDNG", counterparty="X" * 300)
    transaction = Transaction.from_record(7, "hash", record)

    assert transaction.account_id == 7
    assert transaction.status == TransactionStatus.PENDING
    assert transaction.counterparty == "X" * COUNTERPARTY_MAX_LENGTH
    assert not transaction.update_from(record)

    assert transaction.update_from(replace(record, bank_status="BOOK"))
    assert transaction.status == TransactionStatus.BOOKED


def test_discarded_records() -> None:
    assert make_record("1", "1", status="CNCL").is_discarded
    assert make_record("1", "1", status="RJCT").is_discarded
    assert not make_record("1", "1", status="PDNG").is_discarded


def test_sync_run_transitions() -> None:
    run = SyncRun.start(1, NOW)
    assert (run.status, run.finished_at) == (SyncStatus.RUNNING, None)

    run.succeed(fetched=3, inserted=2, now=NOW)
    assert (run.status, run.fetched_count, run.inserted_count) == (
        SyncStatus.SUCCESS,
        3,
        2,
    )

    run.fail("x" * 5000, NOW)
    assert run.status == SyncStatus.FAILED
    assert run.error is not None and len(run.error) == SYNC_ERROR_MAX_LENGTH


@pytest.mark.parametrize(
    ("iban", "expected"),
    [
        ("ES9100810000000000001234", "ES******************1234"),
        ("ES91 0081 0000 0000 0000 1234", "ES******************1234"),
        ("ES12", "****"),
        (None, None),
        ("", None),
    ],
)
def test_mask_iban(iban: str | None, expected: str | None) -> None:
    assert mask_iban(iban) == expected


def test_sync_date_from() -> None:
    assert sync_date_from(None, 7) is None
    assert sync_date_from(date(2026, 10, 1), 3) == date(2026, 9, 28)


def test_needs_catch_up() -> None:
    now = datetime(2026, 12, 20, tzinfo=UTC)
    assert needs_catch_up(None, now)
    assert needs_catch_up(now - timedelta(hours=25), now)
    assert not needs_catch_up(now - timedelta(hours=23), now)
