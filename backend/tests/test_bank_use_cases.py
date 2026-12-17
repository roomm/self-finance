from datetime import timedelta

import pytest

from bank_poc.application.errors import AccountNotFoundError, BankNotFoundError
from bank_poc.application.use_cases.complete_bank_authorization import (
    CompleteBankAuthorization,
)
from bank_poc.application.use_cases.get_bank_status import (
    BankStatusView,
    GetBankStatus,
)
from bank_poc.application.use_cases.import_bank_data import (
    ImportBankSession,
    ImportTransactions,
)
from bank_poc.application.use_cases.list_sync_runs import ListSyncRuns
from bank_poc.application.use_cases.manage_accounts import AccountInput, UpdateAccount
from bank_poc.application.use_cases.start_bank_authorization import (
    StartBankAuthorization,
)
from bank_poc.domain.banking import (
    AUTH_REQUEST_TTL,
    MAX_CONSENT,
    Account,
    BankAuthRequest,
    BankSession,
    BankSessionStatus,
    SyncRun,
    SyncStatus,
    Transaction,
)
from bank_poc.domain.errors import AuthorizationError
from tests.fakes import (
    NOW,
    FakeGateway,
    FakeGatewayError,
    InMemoryUnitOfWork,
    authorized_session,
    make_record,
)

REDIRECT = "http://app.test/callback"


@pytest.fixture
def uow() -> InMemoryUnitOfWork:
    return InMemoryUnitOfWork()


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway(session=authorized_session())


def start(uow: InMemoryUnitOfWork, gateway: FakeGateway) -> str:
    use_case = StartBankAuthorization(
        uow, gateway, redirect_url=REDIRECT, clock=lambda: NOW
    )
    use_case.execute(aspsp_name="Banco Sabadell", aspsp_country="ES")
    return gateway.authorizations[-1]["state"]


def complete(
    uow: InMemoryUnitOfWork,
    gateway: FakeGateway,
    state: str,
    *,
    later: timedelta = timedelta(0),
) -> None:
    CompleteBankAuthorization(uow, gateway, clock=lambda: NOW + later).execute(
        state=state, code="c0de"
    )


def test_start_authorization_stores_state(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    old = BankAuthRequest.new(
        aspsp_name="x", aspsp_country="ES", now=NOW - AUTH_REQUEST_TTL * 2
    )
    uow.auth_requests.add(old)
    uow.store.commit()

    state = start(uow, gateway)

    [call] = gateway.authorizations
    assert call["redirect_url"] == REDIRECT
    assert NOW + MAX_CONSENT - call["valid_until"] < timedelta(minutes=2)
    requests: list[BankAuthRequest] = uow.store.all(BankAuthRequest)
    assert [r.state for r in requests] == [state]


def test_start_authorization_unknown_bank(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    use_case = StartBankAuthorization(uow, gateway, redirect_url=REDIRECT)

    with pytest.raises(BankNotFoundError, match="Banco Inventado"):
        use_case.execute(aspsp_name="Banco Inventado", aspsp_country="ES")
    assert uow.store.all(BankAuthRequest) == []


def test_complete_authorization_saves_the_consent(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    complete(uow, gateway, start(uow, gateway))

    [bank_session] = uow.store.all(BankSession)
    assert bank_session.status == BankSessionStatus.ACTIVE
    accounts: list[Account] = uow.store.all(Account)
    assert [(a.uid, a.bank_session) for a in accounts] == [
        ("uid-main", bank_session),
        ("uid-savings", bank_session),
    ]


def test_state_can_only_be_used_once(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    state = start(uow, gateway)
    complete(uow, gateway, state)

    with pytest.raises(AuthorizationError) as exc_info:
        complete(uow, gateway, state)
    assert exc_info.value.reason == "invalid_state"


@pytest.mark.parametrize(
    ("state", "later", "reason"),
    [
        ("unknown", timedelta(), "invalid_state"),
        (None, AUTH_REQUEST_TTL + timedelta(minutes=1), "expired_state"),
    ],
)
def test_invalid_state_is_rejected(
    uow: InMemoryUnitOfWork,
    gateway: FakeGateway,
    state: str | None,
    later: timedelta,
    reason: str,
) -> None:
    started = start(uow, gateway)

    with pytest.raises(AuthorizationError) as exc_info:
        complete(uow, gateway, state or started, later=later)
    assert exc_info.value.reason == reason
    assert uow.store.all(BankSession) == []


def test_state_is_consumed_even_if_the_bank_fails(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    state = start(uow, gateway)
    gateway.error = FakeGatewayError("bank down")

    with pytest.raises(FakeGatewayError):
        complete(uow, gateway, state)

    [request] = uow.store.all(BankAuthRequest)
    assert request.consumed_at == NOW


def test_reconnecting_keeps_accounts(
    uow: InMemoryUnitOfWork, gateway: FakeGateway
) -> None:
    complete(uow, gateway, start(uow, gateway))
    [first, _] = uow.store.all(Account)

    gateway.session = authorized_session("session-2", uid_suffix="-new")
    complete(uow, gateway, start(uow, gateway))

    accounts: list[Account] = uow.store.all(Account)
    assert [a.uid for a in accounts] == ["uid-main-new", "uid-savings-new"]
    assert accounts[0] is first
    assert first.bank_session is not None
    assert first.bank_session.session_id == "session-2"


def status(uow: InMemoryUnitOfWork) -> BankStatusView:
    return GetBankStatus(uow, consent_warning_days=14, clock=lambda: NOW).execute()


def test_status_without_connection(uow: InMemoryUnitOfWork) -> None:
    view = status(uow)

    assert (view.connected, view.reauthorization_required) == (False, True)
    assert view.status is None
    assert view.accounts == []


@pytest.mark.parametrize(("days", "expires_soon"), [(60, False), (10, True)])
def test_status_with_active_consent(
    uow: InMemoryUnitOfWork, days: int, expires_soon: bool
) -> None:
    account = uow.add_account(valid_until=NOW + timedelta(days=days, minutes=5))
    uow.transactions.add(
        Transaction.from_record(account.id, "h", make_record("1", "1"))
    )
    run = SyncRun.start(account.id, NOW)
    run.fail("boom", NOW)
    uow.sync_runs.add(run)
    uow.store.commit()

    view = status(uow)

    assert (view.connected, view.days_left, view.expires_soon) == (
        True,
        days,
        expires_soon,
    )
    [account_view] = view.accounts
    assert account_view.iban == "ES******************1234"
    assert account_view.transaction_count == 1
    assert (account_view.last_sync_status, account_view.last_sync_error) == (
        SyncStatus.FAILED,
        "boom",
    )


def test_status_with_expired_consent(uow: InMemoryUnitOfWork) -> None:
    uow.add_account(valid_until=NOW - timedelta(days=1))

    view = status(uow)

    assert (view.connected, view.status, view.days_left) == (
        False,
        BankSessionStatus.EXPIRED,
        0,
    )
    assert view.reauthorization_required


def test_ignore_account(uow: InMemoryUnitOfWork) -> None:
    account = uow.add_account()

    updated = UpdateAccount(uow).execute(account.id, AccountInput(ignored=True))

    assert (updated.ignored, updated.iban) == (True, "ES******************1234")
    assert uow.commits == 1
    assert [a.ignored for a in status(uow).accounts] == [True]
    with pytest.raises(AccountNotFoundError, match="999"):
        UpdateAccount(uow).execute(999, AccountInput(ignored=False))


def test_list_sync_runs_most_recent_first(uow: InMemoryUnitOfWork) -> None:
    account = uow.add_account()
    for minutes in (1, 3, 2):
        uow.sync_runs.add(SyncRun.start(account.id, NOW + timedelta(minutes=minutes)))
    uow.store.commit()

    runs = ListSyncRuns(uow).execute(2)

    assert [r.started_at.minute for r in runs] == [3, 2]


def test_import_session_and_transactions(uow: InMemoryUnitOfWork) -> None:
    imported = ImportBankSession(uow, clock=lambda: NOW).execute(authorized_session())
    assert (imported.status, imported.account_count) == (BankSessionStatus.ACTIVE, 2)

    savings = "ES9100810000000000005678"
    records = [
        make_record("1", "-1", own_iban=savings),
        make_record("2", "-2", own_iban=savings, status="CNCL"),
        make_record("3", "-3", own_iban="ES000"),
    ]
    first = ImportTransactions(uow).execute(records, account_uid=None)
    again = ImportTransactions(uow).execute(records, account_uid=None)

    assert first.masked_iban == "ES******************5678"
    assert (first.stats.inserted, first.stats.skipped) == (2, 1)
    assert (again.stats.inserted, again.stats.updated) == (0, 0)
    account = uow.accounts.get_by_uid("uid-savings")
    assert account is not None
    transactions: list[Transaction] = uow.store.all(Transaction)
    assert {t.account_id for t in transactions} == {account.id}


def test_import_transactions_unknown_account(uow: InMemoryUnitOfWork) -> None:
    ImportBankSession(uow, clock=lambda: NOW).execute(authorized_session())

    with pytest.raises(AccountNotFoundError, match="uid-x"):
        ImportTransactions(uow).execute([], account_uid="uid-x")
    with pytest.raises(AccountNotFoundError, match="specify its uid"):
        ImportTransactions(uow).execute(
            [make_record("1", "-1", own_iban="ES000")], account_uid=None
        )
