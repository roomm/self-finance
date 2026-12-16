"""Categories API: list, review queue, confirm and correct."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.api.deps import get_classifier, get_session_factory
from bank_poc.config import Settings, get_settings
from bank_poc.domain.banking import Account, Transaction, TransactionStatus
from bank_poc.domain.categories import TransactionCategory
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from bank_poc.main import app


@pytest.fixture
def api(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    settings = Settings(ai_confidence_threshold=Decimal("0.8"))
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_classifier] = lambda: None
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def category_ids(api: TestClient) -> dict[str, int]:
    response = api.get("/api/categories")
    assert response.status_code == 200
    return {c["path"]: c["id"] for c in response.json()}


@pytest.fixture
def transactions(session_factory: sessionmaker[Session]) -> list[int]:
    """Ids of three transactions, newest first."""
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        account = Account(identification_hash="hash-a", uid="uid-a", currency="EUR")
        uow.accounts.add(account)
        uow.commit()
        rows = [
            Transaction(
                account_id=account.id,
                dedup_hash=f"h{day}",
                status=TransactionStatus.BOOKED,
                amount=Decimal("-12.30"),
                currency="EUR",
                raw={},
                booking_date=date(2026, 12, day),
                description=description,
            )
            for day, description in [(3, "BAR PACO"), (2, "BAR PACO"), (1, "TPV 99")]
        ]
        for row in rows:
            uow.transactions.add(row)
        uow.commit()
        return [row.id for row in rows]


def suggest(
    session_factory: sessionmaker[Session],
    transaction_id: int,
    category_id: int,
    confidence: str,
) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        uow.transaction_categories.add(
            TransactionCategory.by_ai(transaction_id, category_id, Decimal(confidence))
        )
        uow.commit()


def test_list_seeded_categories(api: TestClient) -> None:
    categories = api.get("/api/categories").json()

    paths = [c["path"] for c in categories]
    assert paths == sorted(paths)
    market = next(c for c in categories if c["path"] == "Alimentación > Supermercado")
    parent = next(c for c in categories if c["id"] == market["parent_id"])
    assert (market["name"], market["kind"]) == ("Supermercado", "expense")
    assert (parent["name"], parent["parent_id"]) == ("Alimentación", None)


def test_review_queue(
    api: TestClient,
    session_factory: sessionmaker[Session],
    category_ids: dict[str, int],
    transactions: list[int],
) -> None:
    market = category_ids["Alimentación > Supermercado"]
    newest, middle, oldest = transactions
    suggest(session_factory, newest, market, "0.3")
    suggest(session_factory, middle, market, "0.95")
    suggest(session_factory, oldest, market, "0.5")

    page = api.get("/api/review", params={"limit": 1}).json()
    rest = api.get("/api/review", params={"limit": 1, "offset": 1}).json()

    assert page == {
        "total": 2,
        "items": [
            {
                "transaction_id": newest,
                "booking_date": "2026-12-03",
                "amount": "-12.30",
                "currency": "EUR",
                "description": "BAR PACO",
                "counterparty": None,
                "category_id": market,
                "category_path": "Alimentación > Supermercado",
                "confidence": "0.300",
            }
        ],
    }
    assert [i["transaction_id"] for i in rest["items"]] == [oldest]


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}])
def test_review_queue_validates_paging(api: TestClient, params: dict[str, int]) -> None:
    assert api.get("/api/review", params=params).status_code == 422


def test_confirm(
    api: TestClient,
    session_factory: sessionmaker[Session],
    category_ids: dict[str, int],
    transactions: list[int],
) -> None:
    market = category_ids["Alimentación > Supermercado"]
    suggest(session_factory, transactions[0], market, "0.3")

    response = api.post(f"/api/transactions/{transactions[0]}/category/confirm")

    assert response.status_code == 200
    assert response.json() == {
        "transaction_id": transactions[0],
        "category_id": market,
        "category_path": "Alimentación > Supermercado",
        "source": "ai",
        "confidence": "0.300",
        "confirmed": True,
    }
    assert api.get("/api/review").json()["total"] == 0


def test_confirm_errors(api: TestClient, transactions: list[int]) -> None:
    missing = api.post("/api/transactions/999999/category/confirm")
    uncategorized = api.post(f"/api/transactions/{transactions[0]}/category/confirm")

    assert missing.status_code == 404
    assert uncategorized.status_code == 409


def test_correct_with_rule(
    api: TestClient,
    session_factory: sessionmaker[Session],
    category_ids: dict[str, int],
    transactions: list[int],
) -> None:
    market = category_ids["Alimentación > Supermercado"]
    restaurants = next(
        id_ for path, id_ in category_ids.items() if path.endswith("> Restaurantes")
    )
    newest, middle, oldest = transactions
    suggest(session_factory, middle, market, "0.4")

    response = api.put(
        f"/api/transactions/{newest}/category",
        json={"category_id": restaurants, "rule": {"pattern": "bar paco"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assignment"]["source"] == "manual"
    assert body["assignment"]["confirmed"] is True
    assert body["applied_count"] == 1
    assert isinstance(body["rule_id"], int)
    assert api.get("/api/review").json()["total"] == 0
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        replaced = uow.transaction_categories.get(middle)
        assert replaced is not None
        assert replaced.category_id == restaurants
        assert uow.transaction_categories.get(oldest) is None


def test_correct_without_rule(
    api: TestClient, category_ids: dict[str, int], transactions: list[int]
) -> None:
    market = category_ids["Alimentación > Supermercado"]

    response = api.put(
        f"/api/transactions/{transactions[2]}/category", json={"category_id": market}
    )

    assert response.status_code == 200
    assert response.json()["rule_id"] is None
    assert response.json()["applied_count"] == 0


@pytest.mark.parametrize(
    ("body", "status_code"),
    [
        ({"category_id": 999_999}, 422),
        ({"rule": {"pattern": "(", "match_type": "regex"}}, 422),
        ({"rule": {"pattern": ""}}, 422),
        ({"rule": {"pattern": "x", "priority": -1}}, 422),
        ({"rule": {"pattern": "x", "field": "amount"}}, 422),
    ],
)
def test_correct_validation(
    api: TestClient,
    category_ids: dict[str, int],
    transactions: list[int],
    body: dict[str, object],
    status_code: int,
) -> None:
    payload = {"category_id": category_ids["Alimentación > Supermercado"], **body}

    response = api.put(f"/api/transactions/{transactions[0]}/category", json=payload)

    assert response.status_code == status_code


def test_correct_unknown_transaction(
    api: TestClient, category_ids: dict[str, int]
) -> None:
    response = api.put(
        "/api/transactions/999999/category",
        json={"category_id": category_ids["Alimentación > Supermercado"]},
    )

    assert response.status_code == 404
