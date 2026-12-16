"""In-memory fake of the Enable Banking API, served through httpx2.MockTransport."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from bank_poc.infrastructure.enable_banking.client import EnableBankingClient

BASE_URL = "https://api.bank.test"
APP_ID = "test-app-id"
IBAN_MAIN = "ES9100810000000000001234"
IBAN_SAVINGS = "ES9100810000000000005678"


def make_tx(
    ref: str | None,
    amount: str,
    *,
    indicator: str = "DBIT",
    status: str = "BOOK",
    booking_date: str | None = "2026-12-01",
    remittance: list[str] | None = None,
    counterparty: str | None = "MERCADONA",
    own_iban: str = IBAN_MAIN,
) -> dict[str, Any]:
    party = {"name": counterparty} if counterparty else None
    own = {"iban": own_iban}
    return {
        "entry_reference": ref,
        "status": status,
        "credit_debit_indicator": indicator,
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "booking_date": booking_date,
        "value_date": booking_date,
        "remittance_information": remittance or [f"Movimiento {ref}"],
        "creditor": party if indicator == "DBIT" else None,
        "debtor": party if indicator == "CRDT" else None,
        "debtor_account": own if indicator == "DBIT" else None,
        "creditor_account": own if indicator == "CRDT" else None,
    }


def session_payload(
    session_id: str = "session-1",
    *,
    valid_until: datetime | None = None,
    uid_suffix: str = "",
) -> dict[str, Any]:
    valid_until = valid_until or datetime.now(UTC) + timedelta(days=90)
    return {
        "session_id": session_id,
        "accounts": [
            {
                "uid": f"uid-main{uid_suffix}",
                "identification_hash": "hash-main",
                "account_id": {"iban": IBAN_MAIN},
                "name": "Cuenta Online",
                "product": "Cuenta corriente",
                "cash_account_type": "CACC",
                "currency": "EUR",
            },
            {
                "uid": f"uid-savings{uid_suffix}",
                "identification_hash": "hash-savings",
                "account_id": {"iban": IBAN_SAVINGS},
                "name": "Cuenta Ahorro",
                "cash_account_type": "CACC",
                "currency": "EUR",
            },
        ],
        "aspsp": {"name": "Banco Sabadell", "country": "ES"},
        "psu_type": "personal",
        "access": {"valid_until": valid_until.isoformat()},
    }


@dataclass
class FakeBank:
    """Configurable fake. `pages[uid]` is a list of transaction pages."""

    pages: dict[str, list[list[dict[str, Any]]]] = field(default_factory=dict)
    session: dict[str, Any] = field(default_factory=session_payload)
    aspsps: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "name": "Banco Sabadell",
                "country": "ES",
                "maximum_consent_validity": 15552000,
            },
            {"name": "Otro Banco", "country": "ES"},
        ]
    )
    requests: list[httpx2.Request] = field(default_factory=list)
    # Always answer with this continuation key (to simulate a broken pagination)
    stuck_continuation_key: str | None = None
    # Page index -> error code returned (HTTP 400) instead of that page
    page_errors: dict[int, str] = field(default_factory=dict)
    # Responses returned before the normal behaviour: (status, body, headers)
    queued_errors: list[tuple[int, dict[str, Any], dict[str, str]]] = field(
        default_factory=list
    )

    def fail(
        self,
        status: int,
        error: str | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = {"message": "Fake failure", "code": status, "error": error}
        self.queued_errors.append((status, body, headers or {}))

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.queued_errors:
            status, body, headers = self.queued_errors.pop(0)
            return httpx2.Response(status, json=body, headers=headers)

        path = request.url.path
        if request.method == "GET" and path == "/aspsps":
            country = request.url.params.get("country")
            return httpx2.Response(
                200,
                json={"aspsps": [a for a in self.aspsps if a["country"] == country]},
            )
        if request.method == "POST" and path == "/auth":
            body = json.loads(request.content)
            return httpx2.Response(
                200,
                json={
                    "url": f"https://bank.test/authorize?state={body['state']}",
                    "authorization_id": "auth-1",
                },
            )
        if request.method == "POST" and path == "/sessions":
            return httpx2.Response(200, json=self.session)
        if request.method == "GET" and path.startswith("/accounts/"):
            uid = path.split("/")[2]
            pages = self.pages.get(uid, [[]])
            key = request.url.params.get("continuation_key")
            index = int(key) if key and key.isdigit() else 0
            if index in self.page_errors:
                error = {"message": "Fake failure", "error": self.page_errors[index]}
                return httpx2.Response(400, json=error)
            body: dict[str, Any] = {"transactions": pages[index]}
            if self.stuck_continuation_key:
                body["continuation_key"] = self.stuck_continuation_key
            elif index + 1 < len(pages):
                body["continuation_key"] = str(index + 1)
            return httpx2.Response(200, json=body)
        return httpx2.Response(404, json={"message": "Not found", "error": "NOT_FOUND"})

    def transaction_requests(self) -> list[httpx2.Request]:
        return [r for r in self.requests if r.url.path.startswith("/accounts/")]


@pytest.fixture(scope="session")
def rsa_key_pair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    return private, public


@pytest.fixture
def fake_bank() -> FakeBank:
    return FakeBank()


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def bank_client(
    fake_bank: FakeBank, rsa_key_pair: tuple[str, str], sleeps: list[float]
) -> Iterator[EnableBankingClient]:
    client = EnableBankingClient(
        APP_ID,
        rsa_key_pair[0],
        base_url=BASE_URL,
        transport=httpx2.MockTransport(fake_bank.handle),
        sleep=sleeps.append,
    )
    yield client
    client.close()
