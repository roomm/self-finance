from datetime import date
from pathlib import Path

import jwt
import pytest

from bank_poc.config import Settings
from bank_poc.infrastructure.enable_banking.client import (
    EnableBankingClient,
    EnableBankingError,
)
from tests.fake_bank import APP_ID, FakeBank, make_tx


def test_requests_are_signed_with_a_cached_jwt(
    bank_client: EnableBankingClient,
    fake_bank: FakeBank,
    rsa_key_pair: tuple[str, str],
) -> None:
    bank_client.get_aspsps("ES")
    bank_client.get_aspsps("ES")

    tokens = [
        r.headers["Authorization"].removeprefix("Bearer ") for r in fake_bank.requests
    ]
    assert tokens[0] == tokens[1]
    assert jwt.get_unverified_header(tokens[0])["kid"] == APP_ID
    claims = jwt.decode(
        tokens[0],
        rsa_key_pair[1],
        algorithms=["RS256"],
        audience="api.enablebanking.com",
    )
    assert claims["iss"] == "enablebanking.com"
    assert claims["exp"] - claims["iat"] <= 24 * 3600


def test_get_aspsps_filters_by_country(bank_client: EnableBankingClient) -> None:
    aspsps = bank_client.get_aspsps("ES")

    assert [a.name for a in aspsps] == ["Banco Sabadell", "Otro Banco"]
    assert aspsps[0].maximum_consent_validity == 15552000


def test_retries_rate_limit_honouring_retry_after(
    bank_client: EnableBankingClient, fake_bank: FakeBank, sleeps: list[float]
) -> None:
    fake_bank.fail(429, "ASPSP_RATE_LIMIT_EXCEEDED", headers={"Retry-After": "5"})
    fake_bank.fail(503)

    assert bank_client.get_aspsps("ES")
    assert sleeps == [5.0, 2.0]


def test_gives_up_after_max_retries(
    bank_client: EnableBankingClient, fake_bank: FakeBank, sleeps: list[float]
) -> None:
    for _ in range(4):
        fake_bank.fail(502)

    with pytest.raises(EnableBankingError) as exc_info:
        bank_client.get_aspsps("ES")

    assert exc_info.value.status_code == 502
    assert len(sleeps) == 3


def test_parses_api_errors(
    bank_client: EnableBankingClient, fake_bank: FakeBank
) -> None:
    fake_bank.fail(401, "EXPIRED_SESSION")

    with pytest.raises(EnableBankingError) as exc_info:
        bank_client.get_transactions_page("uid-main")

    error = exc_info.value
    assert error.error == "EXPIRED_SESSION"
    assert error.session_invalid
    assert (error.consent_lost, error.consent_revoked) == (True, False)
    assert "401 EXPIRED_SESSION" in str(error)


def test_revoked_session_errors(
    bank_client: EnableBankingClient, fake_bank: FakeBank
) -> None:
    fake_bank.fail(401, "REVOKED_SESSION")

    with pytest.raises(EnableBankingError) as exc_info:
        bank_client.get_transactions_page("uid-main")

    assert (exc_info.value.consent_lost, exc_info.value.consent_revoked) == (True, True)


def test_client_errors_are_not_retried(
    bank_client: EnableBankingClient, fake_bank: FakeBank, sleeps: list[float]
) -> None:
    fake_bank.fail(400, "WRONG_REQUEST_PARAMETERS")

    with pytest.raises(EnableBankingError) as exc_info:
        bank_client.get_aspsps("ES")

    assert not exc_info.value.session_invalid
    assert not exc_info.value.consent_lost
    assert sleeps == []


def test_iter_transactions_follows_pagination(
    bank_client: EnableBankingClient, fake_bank: FakeBank
) -> None:
    fake_bank.pages["uid-main"] = [
        [make_tx("1", "10.00")],
        [make_tx("2", "20.00"), make_tx("3", "30.00")],
        [make_tx("4", "40.00")],
    ]

    refs = [t["entry_reference"] for t in bank_client.iter_transactions("uid-main")]

    assert refs == ["1", "2", "3", "4"]
    params = [r.url.params for r in fake_bank.transaction_requests()]
    assert params[0].get("strategy") == "longest"
    assert [p.get("continuation_key") for p in params] == [None, "1", "2"]


def test_iter_transactions_with_date_from(
    bank_client: EnableBankingClient, fake_bank: FakeBank
) -> None:
    list(bank_client.iter_transactions("uid-main", date_from=date(2026, 11, 24)))

    params = fake_bank.transaction_requests()[0].url.params
    assert params.get("date_from") == "2026-11-24"
    assert "strategy" not in params


def test_iter_transactions_detects_pagination_loops(
    bank_client: EnableBankingClient, fake_bank: FakeBank
) -> None:
    fake_bank.stuck_continuation_key = "same"

    with pytest.raises(EnableBankingError, match="continuation key repeated"):
        list(bank_client.iter_transactions("uid-main"))
    assert len(fake_bank.transaction_requests()) == 2


def test_from_settings_requires_configuration(tmp_path: Path) -> None:
    with pytest.raises(EnableBankingError, match="not configured"):
        EnableBankingClient.from_settings(Settings(enable_banking_app_id=""))

    key = tmp_path / "key.pem"
    key.write_text("dummy", encoding="utf-8")
    client = EnableBankingClient.from_settings(
        Settings(enable_banking_app_id="app", enable_banking_key=str(key))
    )
    client.close()
