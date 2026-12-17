import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.api.deps import get_bank_gateway, get_session_factory
from bank_poc.application.use_cases import synchronization as sync_module
from bank_poc.config import Settings, get_settings
from bank_poc.domain.banking import (
    Account,
    BankAuthRequest,
    BankSession,
    BankSessionStatus,
)
from bank_poc.infrastructure.enable_banking.client import EnableBankingClient
from bank_poc.infrastructure.enable_banking.gateway import EnableBankingGateway
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankAuthRequestModel,
    BankSessionModel,
    Base,
    SyncRunModel,
    TransactionModel,
)
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from bank_poc.main import app
from tests.fake_bank import IBAN_MAIN, FakeBank, make_tx, session_payload

FRONTEND = "http://front.test"


def count(db: Session, model: type[Base]) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


@pytest.fixture
def api(
    session_factory: sessionmaker[Session], bank_client: EnableBankingClient
) -> Iterator[TestClient]:
    settings = Settings(frontend_url=FRONTEND, consent_warning_days=14)
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_bank_gateway] = lambda: EnableBankingGateway(
        bank_client
    )
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app, follow_redirects=False) as client:
        yield client
    app.dependency_overrides.clear()


def start_auth(api: TestClient) -> str:
    response = api.post("/api/bank/auth", json={"aspsp_name": "Banco Sabadell"})
    assert response.status_code == 200
    return parse_qs(urlparse(response.json()["url"]).query)["state"][0]


def redirect_params(response: object) -> dict[str, list[str]]:
    location = response.headers["location"]  # type: ignore[attr-defined]
    assert location.startswith(f"{FRONTEND}/?")
    return parse_qs(urlparse(location).query)


def store_active_session(
    session_factory: sessionmaker[Session], *, days: int = 60
) -> None:
    with SqlAlchemyUnitOfWork(session_factory) as uow:
        bank_session = BankSession(
            session_id="s1",
            aspsp_name="Banco Sabadell",
            aspsp_country="ES",
            valid_until=datetime.now(UTC) + timedelta(days=days, minutes=5),
            status=BankSessionStatus.ACTIVE,
        )
        uow.accounts.add(
            Account(
                uid="uid-main",
                identification_hash="hash-main",
                bank_session=bank_session,
                iban=IBAN_MAIN,
                name="Cuenta Online",
                currency="EUR",
            )
        )
        uow.commit()


def test_list_aspsps(api: TestClient) -> None:
    response = api.get("/api/bank/aspsps", params={"country": "ES"})

    assert response.status_code == 200
    assert response.json()[0] == {
        "name": "Banco Sabadell",
        "country": "ES",
        "maximum_consent_validity": 15552000,
    }


def test_start_auth_returns_bank_url_and_stores_state(
    api: TestClient, fake_bank: FakeBank, session_factory: sessionmaker[Session]
) -> None:
    state = start_auth(api)

    body = json.loads(fake_bank.requests[-1].content)
    assert body["state"] == state
    assert body["redirect_url"] == Settings().enable_banking_redirect_url
    valid_until = datetime.fromisoformat(body["access"]["valid_until"])
    assert timedelta(days=179) < valid_until - datetime.now(UTC) <= timedelta(days=180)
    with session_factory() as db:
        assert db.scalar(select(BankAuthRequestModel.state)) == state


def test_start_auth_unknown_bank(api: TestClient) -> None:
    response = api.post("/api/bank/auth", json={"aspsp_name": "Banco Inventado"})

    assert response.status_code == 404


def test_callback_stores_session_and_syncs(
    api: TestClient, fake_bank: FakeBank, session_factory: sessionmaker[Session]
) -> None:
    fake_bank.pages["uid-main"] = [[make_tx("1", "10.00"), make_tx("2", "20.00")]]
    state = start_auth(api)

    response = api.get("/api/bank/callback", params={"code": "c0de", "state": state})

    assert response.status_code == 303
    assert redirect_params(response) == {"bank": ["connected"]}
    with session_factory() as db:
        bank_session = db.scalars(select(BankSessionModel)).one()
        assert bank_session.status == BankSessionStatus.ACTIVE
        accounts = db.scalars(select(AccountModel).order_by(AccountModel.id)).all()
        assert [a.uid for a in accounts] == ["uid-main", "uid-savings"]
        assert all(a.bank_session is bank_session for a in accounts)
        assert count(db, TransactionModel) == 2
        assert count(db, SyncRunModel) == 2


def test_callback_state_can_only_be_used_once(api: TestClient) -> None:
    state = start_auth(api)
    api.get("/api/bank/callback", params={"code": "c0de", "state": state})

    response = api.get("/api/bank/callback", params={"code": "c0de", "state": state})

    assert redirect_params(response) == {"bank": ["error"], "reason": ["invalid_state"]}


def test_callback_rejects_unknown_and_expired_state(
    api: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with SqlAlchemyUnitOfWork(session_factory) as uow:
        uow.auth_requests.add(
            BankAuthRequest(
                state="old",
                aspsp_name="Banco Sabadell",
                aspsp_country="ES",
                created_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        uow.commit()

    unknown = api.get("/api/bank/callback", params={"code": "x", "state": "nope"})
    expired = api.get("/api/bank/callback", params={"code": "x", "state": "old"})

    assert redirect_params(unknown)["reason"] == ["invalid_state"]
    assert redirect_params(expired)["reason"] == ["expired_state"]


def test_callback_with_bank_error(api: TestClient) -> None:
    response = api.get(
        "/api/bank/callback",
        params={"error": "access_denied", "error_description": "User cancelled"},
    )

    assert redirect_params(response) == {"bank": ["error"], "reason": ["access_denied"]}


def test_reconnecting_keeps_accounts_and_transactions(
    api: TestClient, fake_bank: FakeBank, session_factory: sessionmaker[Session]
) -> None:
    fake_bank.pages["uid-main"] = [[make_tx("1", "10.00")]]
    api.get("/api/bank/callback", params={"code": "a", "state": start_auth(api)})

    fake_bank.session = session_payload("session-2", uid_suffix="-new")
    fake_bank.pages["uid-main-new"] = [[make_tx("1", "10.00"), make_tx("2", "5.00")]]
    api.get("/api/bank/callback", params={"code": "b", "state": start_auth(api)})

    with session_factory() as db:
        accounts = db.scalars(select(AccountModel).order_by(AccountModel.id)).all()
        assert [a.uid for a in accounts] == ["uid-main-new", "uid-savings-new"]
        assert count(db, TransactionModel) == 2


def test_status_without_connection(api: TestClient) -> None:
    response = api.get("/api/bank/status")

    assert response.status_code == 200
    data = response.json()
    assert data["connected"] is False
    assert data["reauthorization_required"] is True
    assert data["accounts"] == []


@pytest.mark.parametrize(("days", "expires_soon"), [(60, False), (10, True)])
def test_status_with_active_consent(
    api: TestClient,
    session_factory: sessionmaker[Session],
    days: int,
    expires_soon: bool,
) -> None:
    store_active_session(session_factory, days=days)

    data = api.get("/api/bank/status").json()

    assert data["connected"] is True
    assert data["days_left"] == days
    assert data["expires_soon"] is expires_soon
    assert data["reauthorization_required"] is False
    [account] = data["accounts"]
    assert account["iban"] == "ES******************1234"
    assert account["last_sync_status"] is None


def test_status_with_expired_consent(
    api: TestClient, session_factory: sessionmaker[Session]
) -> None:
    store_active_session(session_factory, days=-1)

    data = api.get("/api/bank/status").json()

    assert data["connected"] is False
    assert data["status"] == "expired"
    assert data["days_left"] == 0
    assert data["reauthorization_required"] is True


def test_ignore_account(
    api: TestClient, session_factory: sessionmaker[Session]
) -> None:
    store_active_session(session_factory)
    [account] = api.get("/api/bank/status").json()["accounts"]
    assert account["ignored"] is False

    response = api.put(f"/api/bank/accounts/{account['id']}", json={"ignored": True})

    assert response.status_code == 200
    assert response.json() == {
        "id": account["id"],
        "name": "Cuenta Online",
        "iban": "ES******************1234",
        "currency": "EUR",
        "ignored": True,
    }
    assert api.get("/api/bank/status").json()["accounts"][0]["ignored"] is True
    assert api.put("/api/bank/accounts/999", json={"ignored": True}).status_code == 404
    assert api.put(f"/api/bank/accounts/{account['id']}", json={}).status_code == 422


def test_trigger_sync_requires_consent(api: TestClient) -> None:
    response = api.post("/api/sync")

    assert response.status_code == 409


def test_trigger_sync_runs_in_background(
    api: TestClient, fake_bank: FakeBank, session_factory: sessionmaker[Session]
) -> None:
    store_active_session(session_factory)
    fake_bank.pages["uid-main"] = [[make_tx("1", "10.00")]]

    response = api.post("/api/sync")

    assert response.status_code == 202
    runs = api.get("/api/sync/runs").json()
    assert len(runs) == 1
    assert runs[0]["status"] == "success"
    assert runs[0]["inserted_count"] == 1
    status = api.get("/api/bank/status").json()
    assert status["accounts"][0]["transaction_count"] == 1
    assert status["accounts"][0]["last_sync_status"] == "success"


def test_trigger_sync_while_running(
    api: TestClient, session_factory: sessionmaker[Session]
) -> None:
    store_active_session(session_factory)

    with sync_module._sync_lock:  # pyright: ignore[reportPrivateUsage]
        response = api.post("/api/sync")

    assert response.status_code == 409


def test_bank_gateway_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    from bank_poc.api import deps

    def unconfigured() -> EnableBankingGateway:
        raise deps.EnableBankingError("Enable Banking is not configured")

    monkeypatch.setattr(deps, "_bank_gateway", unconfigured)
    with TestClient(app) as client:
        response = client.get("/api/bank/aspsps")

    assert response.status_code == 503


def test_bank_errors_are_bad_gateway(api: TestClient, fake_bank: FakeBank) -> None:
    fake_bank.fail(400, "WRONG_REQUEST_PARAMETERS")
    aspsps = api.get("/api/bank/aspsps")
    fake_bank.fail(400, "WRONG_REQUEST_PARAMETERS")
    auth = api.post("/api/bank/auth", json={"aspsp_name": "Banco Sabadell"})

    assert (aspsps.status_code, auth.status_code) == (502, 502)


def test_callback_when_the_bank_fails(api: TestClient, fake_bank: FakeBank) -> None:
    state = start_auth(api)
    fake_bank.fail(400, "WRONG_AUTHORIZATION_CODE")

    response = api.get("/api/bank/callback", params={"code": "c0de", "state": state})

    assert redirect_params(response) == {"bank": ["error"], "reason": ["bank_error"]}


def test_list_sync_runs_limit_is_validated(api: TestClient) -> None:
    assert api.get("/api/sync/runs", params={"limit": 0}).status_code == 422
    assert api.get("/api/sync/runs", params={"limit": 201}).status_code == 422
