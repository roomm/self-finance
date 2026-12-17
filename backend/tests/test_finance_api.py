"""Finance API: transactions, rules, dashboard, budgets, goals and AI settings."""

import csv
import io
import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.api.deps import get_classifier, get_session_factory, get_today
from bank_poc.api.transactions import CSV_COLUMNS
from bank_poc.config import Settings, get_settings
from bank_poc.domain.banking import Account, Transaction, TransactionStatus
from bank_poc.domain.categories import TransactionCategory
from bank_poc.domain.settings import AIProvider
from bank_poc.infrastructure.ai.providers import LLMError
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from bank_poc.main import app, openapi_json

TODAY = date(2026, 3, 15)
OPENAPI_FILE = Path(__file__).parents[2] / "frontend" / "src" / "api" / "openapi.json"


@pytest.fixture
def api(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    settings = Settings(
        llm_provider=AIProvider.NONE, ai_confidence_threshold=Decimal("0.8")
    )
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_classifier] = lambda: None
    app.dependency_overrides[get_today] = lambda: lambda: TODAY
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def category_ids(api: TestClient) -> dict[str, int]:
    return {c["path"]: c["id"] for c in api.get("/api/categories").json()}


@pytest.fixture
def ledger(
    session_factory: sessionmaker[Session], category_ids: dict[str, int]
) -> dict[str, int]:
    """Transaction ids by name; all of them in March 2026."""
    rows = {
        "market": ("-45.20", 2, "MERCADONA", "Alimentación > Supermercado"),
        "cafe": ("-3.50", 5, "CAFÉ CENTRAL", "Alimentación > Cafeterías"),
        "salary": ("2000.00", 1, "NOMINA MARZO", "Ingresos > Nómina"),
        "move": ("-500.00", 3, "TRASPASO", "Transferencias > Entre cuentas propias"),
        "loose": ("-9.99", 10, "=HYPERLINK(1)", None),
    }
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        account = Account(identification_hash="hash-a", uid="uid-a", currency="EUR")
        uow.accounts.add(account)
        uow.commit()
        transactions = {
            name: Transaction(
                account_id=account.id,
                dedup_hash=f"hash-{name}",
                status=TransactionStatus.BOOKED,
                amount=Decimal(amount),
                currency="EUR",
                raw={},
                booking_date=date(2026, 3, day),
                description=description,
            )
            for name, (amount, day, description, _path) in rows.items()
        }
        for transaction in transactions.values():
            uow.transactions.add(transaction)
        uow.commit()
        for name, (*_, path) in rows.items():
            if path is not None:
                uow.transaction_categories.add(
                    TransactionCategory.manual(
                        transactions[name].id, category_ids[path]
                    )
                )
        uow.commit()
        return {name: t.id for name, t in transactions.items()}


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


# Transactions


def test_list_transactions_newest_first_with_total(
    api: TestClient, ledger: dict[str, int]
) -> None:
    page = ok(api.get("/api/transactions", params={"limit": 2, "offset": 1}))

    assert page["total"] == 5
    assert [t["id"] for t in page["items"]] == [ledger["cafe"], ledger["move"]]
    cafe = page["items"][0]
    assert cafe["amount"] == "-3.50"
    assert cafe["category"]["path"] == "Alimentación > Cafeterías"
    assert (cafe["category"]["source"], cafe["category"]["confirmed"]) == (
        "manual",
        True,
    )


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"text": "café"}, ["cafe"]),
        ({"text": "nómina"}, ["salary"]),
        ({"uncategorized": True}, ["loose"]),
        ({"min_amount": "0"}, ["salary"]),
        ({"max_amount": "-45.20"}, ["move", "market"]),
        ({"date_from": "2026-03-05", "date_to": "2026-03-10"}, ["loose", "cafe"]),
    ],
)
def test_filter_transactions(
    api: TestClient,
    ledger: dict[str, int],
    params: dict[str, Any],
    expected: list[str],
) -> None:
    page = ok(api.get("/api/transactions", params=params))

    assert [t["id"] for t in page["items"]] == [ledger[name] for name in expected]
    assert page["total"] == len(expected)


def test_filter_transactions_by_category_includes_subcategories(
    api: TestClient, ledger: dict[str, int], category_ids: dict[str, int]
) -> None:
    params = {"category_id": category_ids["Alimentación"]}

    page = ok(api.get("/api/transactions", params=params))

    assert [t["id"] for t in page["items"]] == [ledger["cafe"], ledger["market"]]


def test_filter_transactions_by_unknown_category(api: TestClient) -> None:
    response = api.get("/api/transactions", params={"category_id": 999_999})

    assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 501}, {"offset": -1}, {"text": "x" * 201}],
)
def test_invalid_transaction_page(api: TestClient, params: dict[str, Any]) -> None:
    assert api.get("/api/transactions", params=params).status_code == 422


def test_export_transactions_csv(api: TestClient, ledger: dict[str, int]) -> None:
    response = api.get("/api/transactions/export", params={"text": "a"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "transactions.csv" in response.headers["content-disposition"]
    assert response.content.startswith(b"\xef\xbb\xbf")
    text = response.content.decode("utf-8-sig")
    assert "\r\n" in text
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    assert list(rows[0]) == list(CSV_COLUMNS)
    by_id = {int(row["id"]): row for row in rows}
    assert set(by_id) == {ledger[n] for n in ("market", "cafe", "salary", "move")}
    market = by_id[ledger["market"]]
    assert market["amount"] == "-45.20"
    assert market["category"] == "Alimentación > Supermercado"
    assert (market["category_source"], market["category_confirmed"]) == (
        "manual",
        "true",
    )


def test_export_escapes_formulas(api: TestClient, ledger: dict[str, int]) -> None:
    response = api.get("/api/transactions/export", params={"uncategorized": True})

    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [row["description"] for row in rows] == ["'=HYPERLINK(1)"]
    assert rows[0]["category"] == ""


# Rules


def test_rule_crud(
    api: TestClient, ledger: dict[str, int], category_ids: dict[str, int]
) -> None:
    category_id = category_ids["Compras"]
    body = {"category_id": category_id, "pattern": "hyperlink"}

    created = ok(api.post("/api/rules", json=body), 201)
    rule_id = created["rule"]["id"]
    listed = ok(api.get("/api/rules", params={"category_id": category_id}))
    updated = ok(
        api.put(
            f"/api/rules/{rule_id}",
            json=body | {"pattern": "other", "priority": 5, "is_active": False},
        )
    )
    ok(api.delete(f"/api/rules/{rule_id}"), 204)

    # The uncategorized transaction is assigned
    assert created["applied_count"] == 1
    assert created["rule"]["field"] == "description"
    assert created["rule"]["match_type"] == "contains"
    assert rule_id in [r["id"] for r in listed]
    assert (updated["rule"]["priority"], updated["rule"]["is_active"]) == (5, False)
    assert api.get(f"/api/rules/{rule_id}").status_code == 404
    loose = ok(api.get("/api/transactions", params={"text": "hyperlink"}))
    assert loose["items"][0]["category"]["id"] == category_id


def test_preview_rule(api: TestClient, ledger: dict[str, int]) -> None:
    preview = ok(
        api.post("/api/rules/preview", json={"pattern": "a", "match_type": "contains"})
    )

    # Manual categories are never overwritten by rules
    assert preview["total"] == 4
    assert preview["applicable"] == 0
    assert preview["sample"][0]["id"] == ledger["cafe"]


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"category_id": 999_999, "pattern": "x"}, 422),
        ({"category_id": 1, "pattern": ""}, 422),
        ({"category_id": 1, "pattern": "(", "match_type": "regex"}, 422),
        ({"category_id": 1, "pattern": "x", "priority": -1}, 422),
    ],
)
def test_invalid_rule(api: TestClient, body: dict[str, Any], status: int) -> None:
    assert api.post("/api/rules", json=body).status_code == status


def test_missing_rule(api: TestClient) -> None:
    body = {"category_id": 1, "pattern": "x"}

    assert api.get("/api/rules/999999").status_code == 404
    assert api.put("/api/rules/999999", json=body).status_code == 404
    assert api.delete("/api/rules/999999").status_code == 404


# Categories


def test_category_crud(api: TestClient, category_ids: dict[str, int]) -> None:
    body = {"name": "Mascotas", "kind": "expense"}

    created = ok(api.post("/api/categories", json=body), 201)
    child = ok(
        api.post(
            "/api/categories", json={"name": "Veterinario", "parent_id": created["id"]}
        ),
        201,
    )
    renamed = ok(
        api.put(
            f"/api/categories/{child['id']}",
            json={"name": "Vet", "parent_id": created["id"]},
        )
    )
    fetched = ok(api.get(f"/api/categories/{child['id']}"))
    deleted = ok(api.delete(f"/api/categories/{child['id']}"))

    assert created["path"] == "Mascotas"
    assert (child["kind"], child["parent_id"]) == ("expense", created["id"])
    assert renamed["path"] == fetched["path"] == "Mascotas > Vet"
    assert deleted == {"moved_transactions": 0, "moved_rules": 0}
    assert api.get(f"/api/categories/{child['id']}").status_code == 404


def test_delete_category_moving_its_transactions(
    api: TestClient, ledger: dict[str, int], category_ids: dict[str, int]
) -> None:
    # A new category: seeded ones would stay deleted for the next tests
    bars = ok(
        api.post(
            "/api/categories",
            json={"name": "Bares", "parent_id": category_ids["Alimentación"]},
        ),
        201,
    )["id"]
    restaurants = category_ids["Alimentación > Restaurantes"]
    correction = {"category_id": bars}
    ok(api.put(f"/api/transactions/{ledger['cafe']}/category", json=correction))

    deleted = ok(
        api.delete(f"/api/categories/{bars}", params={"reassign_to": restaurants})
    )

    assert deleted["moved_transactions"] == 1
    page = ok(api.get("/api/transactions", params={"category_id": restaurants}))
    assert [t["id"] for t in page["items"]] == [ledger["cafe"]]


def test_category_errors(api: TestClient, category_ids: dict[str, int]) -> None:
    food = category_ids["Alimentación"]

    duplicate = api.post(
        "/api/categories", json={"name": "Alimentación"} | {"kind": "expense"}
    )
    with_children = api.delete(f"/api/categories/{food}")
    no_kind = api.post("/api/categories", json={"name": "Nueva"})

    assert duplicate.status_code == 409
    assert with_children.status_code == 409
    assert no_kind.status_code == 422
    assert api.get("/api/categories/999999").status_code == 404


# Dashboard


def test_monthly_summary_counts_by_sign(
    api: TestClient, ledger: dict[str, int]
) -> None:
    months = ok(
        api.get(
            "/api/dashboard/monthly",
            params={"from_month": "2026-02", "to_month": "2026-03"},
        )
    )

    assert months == [
        {"month": "2026-02", "income": "0.00", "expenses": "0.00", "net": "0.00"},
        {
            "month": "2026-03",
            "income": "2000.00",
            # Including the transfer
            "expenses": "558.69",
            "net": "1441.31",
        },
    ]


def test_monthly_balances(api: TestClient, ledger: dict[str, int]) -> None:
    months = ok(
        api.get(
            "/api/dashboard/balances",
            params={"from_month": "2026-02", "to_month": "2026-03"},
        )
    )

    account_id = months[0]["accounts"][0]["account_id"]
    assert months == [
        {
            "month": "2026-02",
            "total": "0.00",
            "accounts": [{"account_id": account_id, "balance": None}],
        },
        {
            "month": "2026-03",
            "total": "1441.31",
            "accounts": [{"account_id": account_id, "balance": "1441.31"}],
        },
    ]
    assert len(ok(api.get("/api/dashboard/balances"))) == 12


def test_historical_balances_use_latest_reported_balance(
    api: TestClient, session_factory: sessionmaker[Session]
) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        account = Account(identification_hash="hash-a", uid="uid-a", currency="EUR")
        uow.accounts.add(account)
        uow.commit()
        for day, amount, balance in [
            (date(2026, 1, 15), "100.00", "0.00"),
            (date(2026, 3, 10), "-20.00", "950.00"),
        ]:
            uow.transactions.add(
                Transaction(
                    account_id=account.id,
                    dedup_hash=f"hash-{day}",
                    status=TransactionStatus.BOOKED,
                    amount=Decimal(amount),
                    currency="EUR",
                    raw={},
                    booking_date=day,
                    balance_after=Decimal(balance),
                )
            )
        uow.commit()

    historical = ok(
        api.get(
            "/api/dashboard/balances",
            params={"from_month": "2026-01", "to_month": "2026-01"},
        )
    )
    recent = ok(
        api.get(
            "/api/dashboard/balances",
            params={"from_month": "2026-01", "to_month": "2026-03"},
        )
    )

    assert (
        historical[0]
        == recent[0]
        == {
            "month": "2026-01",
            "total": "970.00",
            "accounts": [{"account_id": account.id, "balance": "970.00"}],
        }
    )


def test_dashboard_insights_send_only_aggregates(
    api: TestClient,
    ledger: dict[str, int],
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Provider:
        name = "fake"
        closed = False
        data: dict[str, Any]

        def complete_json(self, *, system: str, user: str, **kwargs: Any) -> Any:
            self.data = json.loads(user)
            return {"summary": "Resumen del mes", "recommendations": ["Revisar gastos"]}

        def close(self) -> None:
            self.closed = True

    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        ignored = Account(
            identification_hash="hash-ignored",
            uid="uid-ignored",
            currency="EUR",
            ignored=True,
        )
        uow.accounts.add(ignored)
        uow.commit()
        uow.transactions.add(
            Transaction(
                account_id=ignored.id,
                dedup_hash="hash-ignored-transaction",
                status=TransactionStatus.BOOKED,
                amount=Decimal("99999.00"),
                currency="EUR",
                raw={},
                booking_date=date(2026, 3, 1),
                balance_after=Decimal("99999.00"),
            )
        )
        uow.commit()

    provider = Provider()
    monkeypatch.setattr(
        "bank_poc.api.dashboard.create_llm_provider", lambda settings: provider
    )
    result = ok(api.post("/api/dashboard/insights", params={"month": "2026-03"}))

    assert result["summary"] == "Resumen del mes"
    assert result["recommendations"] == ["Revisar gastos"]
    assert result["month"] == "2026-03"
    assert result["generated_at"]
    assert provider.closed
    assert provider.data["month"] == "2026-03"
    assert provider.data["income"] == "2000.00"
    assert provider.data["expenses"] == "558.69"
    assert provider.data["total_balance"] == "1441.31"
    assert provider.data["top_expense_categories"]
    assert "description" not in json.dumps(provider.data)
    assert "counterparty" not in json.dumps(provider.data)
    assert "99999" not in json.dumps(provider.data)


def test_dashboard_insights_are_saved_per_month_and_replaced_only_on_success(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Provider:
        answer: dict[str, Any] = {
            "summary": "Primer resumen",
            "recommendations": ["Primera recomendación"],
        }

        def complete_json(self, **kwargs: Any) -> Any:
            return self.answer

        def close(self) -> None:
            pass

    provider = Provider()
    monkeypatch.setattr(
        "bank_poc.api.dashboard.create_llm_provider", lambda settings: provider
    )
    january = {"month": "2026-01"}
    february = {"month": "2026-02"}
    assert ok(api.get("/api/dashboard/insights", params=january)) is None
    first = ok(api.post("/api/dashboard/insights", params=january))
    assert ok(api.get("/api/dashboard/insights", params=january)) == first
    assert ok(api.get("/api/dashboard/insights", params=february)) is None

    provider.answer = {"summary": "Otro mes", "recommendations": ["Otra"]}
    other = ok(api.post("/api/dashboard/insights", params=february))
    provider.answer = {"summary": "", "recommendations": []}
    assert api.post("/api/dashboard/insights", params=january).status_code == 502
    assert ok(api.get("/api/dashboard/insights", params=january)) == first

    provider.answer = {"summary": "Reemplazo", "recommendations": ["Nueva"]}
    replacement = ok(api.post("/api/dashboard/insights", params=january))
    assert replacement["summary"] == "Reemplazo"
    assert replacement["recommendations"] == ["Nueva"]
    assert ok(api.get("/api/dashboard/insights", params=january)) == replacement
    assert ok(api.get("/api/dashboard/insights", params=february)) == other


def test_dashboard_insights_unavailable_and_invalid_output(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("bank_poc.api.dashboard.create_llm_provider", lambda s: None)
    assert api.post("/api/dashboard/insights").status_code == 503

    class Provider:
        name = "fake"
        closed = False

        def complete_json(self, **kwargs: Any) -> Any:
            return {"summary": "", "recommendations": []}

        def close(self) -> None:
            self.closed = True

    provider = Provider()
    monkeypatch.setattr(
        "bank_poc.api.dashboard.create_llm_provider", lambda s: provider
    )
    assert api.post("/api/dashboard/insights").status_code == 502
    assert provider.closed

    def fail(settings: Any) -> None:
        raise LLMError("provider error")

    monkeypatch.setattr("bank_poc.api.dashboard.create_llm_provider", fail)
    response = api.post("/api/dashboard/insights")
    assert response.status_code == 502
    assert "provider error" not in response.text


def test_dashboard_insights_closes_provider_after_failure(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Provider:
        closed = False

        def complete_json(self, **kwargs: Any) -> Any:
            raise LLMError("sensitive provider error")

        def close(self) -> None:
            self.closed = True

    provider = Provider()
    monkeypatch.setattr(
        "bank_poc.api.dashboard.create_llm_provider", lambda settings: provider
    )
    response = api.post("/api/dashboard/insights")
    assert response.status_code == 502
    assert "sensitive provider error" not in response.text
    assert provider.closed


def test_monthly_summary_defaults_to_the_last_12_months(api: TestClient) -> None:
    months = ok(api.get("/api/dashboard/monthly"))

    assert [m["month"] for m in months][::11] == ["2025-04", "2026-03"]


def test_category_totals(api: TestClient, ledger: dict[str, int]) -> None:
    by_category = ok(api.get("/api/dashboard/categories"))
    by_top = ok(api.get("/api/dashboard/categories", params={"grouping": "top"}))
    income = ok(api.get("/api/dashboard/categories", params={"kind": "income"}))

    assert [
        (t["category"] and t["category"]["path"], t["total"]) for t in by_category
    ] == [
        ("Transferencias > Entre cuentas propias", "500.00"),
        ("Alimentación > Supermercado", "45.20"),
        (None, "9.99"),
        ("Alimentación > Cafeterías", "3.50"),
    ]
    assert [(t["category"] and t["category"]["path"], t["count"]) for t in by_top] == [
        ("Transferencias", 1),
        ("Alimentación", 2),
        (None, 1),
    ]
    assert [t["total"] for t in income] == ["2000.00"]


def test_category_trends(api: TestClient, ledger: dict[str, int]) -> None:
    trends = ok(
        api.get(
            "/api/dashboard/trends",
            params={"from_month": "2026-02", "to_month": "2026-03"},
        )
    )

    assert [t["category"] and t["category"]["path"] for t in trends] == [
        "Transferencias",
        "Alimentación",
        None,
    ]
    food = trends[1]
    assert food["total"] == "48.70"
    assert food["months"] == [
        {"month": "2026-02", "amount": "0.00"},
        {"month": "2026-03", "amount": "48.70"},
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"from_month": "2026-13"},
        {"from_month": "2026-1"},
        {"from_month": "2026-03-01"},
        {"from_month": "2026-04", "to_month": "2026-03"},
        {"from_month": "2000-01", "to_month": "2026-03"},
    ],
)
def test_invalid_months(api: TestClient, params: dict[str, str]) -> None:
    assert api.get("/api/dashboard/monthly", params=params).status_code == 422


# Budgets


def test_budget_crud_and_status(
    api: TestClient, ledger: dict[str, int], category_ids: dict[str, int]
) -> None:
    food = category_ids["Alimentación"]
    body = {"category_id": food, "start_month": "2026-01", "limit_amount": "50"}

    created = ok(api.post("/api/budgets", json=body), 201)
    later = ok(
        api.post("/api/budgets", json=body | {"start_month": "2026-04"}),
        201,
    )
    march = ok(api.get("/api/budgets/status", params={"month": "2026-03"}))
    april = ok(api.get("/api/budgets/status", params={"month": "2026-04"}))
    updated = ok(
        api.put(
            f"/api/budgets/{later['id']}",
            json=body | {"start_month": "2026-05", "limit_amount": "10.5"},
        )
    )
    moved_to_january = api.put(f"/api/budgets/{later['id']}", json=body)
    listed = ok(api.get("/api/budgets"))
    ok(api.delete(f"/api/budgets/{created['id']}"), 204)

    assert created["category_path"] == "Alimentación"
    assert created["start_month"] == "2026-01"
    assert march["month"] == "2026-03"
    [status] = march["items"]
    assert status["budget"]["id"] == created["id"]
    progress = status["progress"]
    assert (progress["spent"], progress["remaining"]) == ("48.70", "1.30")
    assert Decimal(progress["ratio"]) == Decimal("0.974")
    assert progress["status"] == "warning"
    assert april["items"][0]["progress"]["spent"] == "0.00"
    assert (updated["start_month"], updated["limit_amount"]) == ("2026-05", "10.5")
    # The same category and month as the other one
    assert moved_to_january.status_code == 409
    assert [b["id"] for b in listed] == [created["id"], later["id"]]
    assert api.get(f"/api/budgets/{created['id']}").status_code == 404


def test_budget_status_defaults_to_this_month(
    api: TestClient, category_ids: dict[str, int]
) -> None:
    body = {
        "category_id": category_ids["Ocio"],
        "start_month": "2026-03",
        "limit_amount": "100",
    }
    ok(api.post("/api/budgets", json=body), 201)

    status = ok(api.get("/api/budgets/status"))

    assert status["month"] == "2026-03"
    assert [i["budget"]["category_path"] for i in status["items"]] == ["Ocio"]


def test_budget_errors(api: TestClient, category_ids: dict[str, int]) -> None:
    body = {
        "category_id": category_ids["Alimentación"],
        "start_month": "2026-01",
        "limit_amount": "50",
    }
    ok(api.post("/api/budgets", json=body), 201)

    duplicate = api.post("/api/budgets", json=body)
    income = api.post(
        "/api/budgets", json=body | {"category_id": category_ids["Ingresos"]}
    )
    negative = api.post("/api/budgets", json=body | {"limit_amount": "-1"})
    cents = api.post("/api/budgets", json=body | {"limit_amount": "1.001"})
    bad_month = api.post("/api/budgets", json=body | {"start_month": "2026-01-01"})

    assert duplicate.status_code == 409
    assert [r.status_code for r in (income, negative, cents, bad_month)] == [422] * 4
    assert api.get("/api/budgets/999999").status_code == 404
    assert api.delete("/api/budgets/999999").status_code == 404


# Goals


def test_goal_crud_and_contributions(api: TestClient) -> None:
    body = {
        "name": "Viaje",
        "target_amount": "1200",
        "target_date": "2026-08-01",
        "current_amount": "200",
    }

    created = ok(api.post("/api/goals", json=body), 201)
    goal_url = f"/api/goals/{created['id']}"
    contributed = ok(api.post(f"{goal_url}/contributions", json={"amount": "1000"}))
    updated = ok(api.put(goal_url, json=body | {"name": "Japón", "target_date": None}))
    listed = ok(api.get("/api/goals"))
    ok(api.delete(goal_url), 204)

    progress = created["progress"]
    # March to August, both included
    assert (progress["months_left"], progress["monthly_contribution"]) == (
        6,
        "166.67",
    )
    assert (progress["remaining"], progress["status"]) == ("1000.00", "in_progress")
    assert contributed["current_amount"] == "1200.00"
    assert contributed["progress"]["status"] == "achieved"
    assert (updated["name"], updated["target_date"]) == ("Japón", None)
    assert updated["progress"]["months_left"] is None
    assert [g["id"] for g in listed] == [created["id"]]
    assert api.get(goal_url).status_code == 404


def test_goal_errors(api: TestClient) -> None:
    created = ok(
        api.post("/api/goals", json={"name": "Coche", "target_amount": "10"}), 201
    )

    withdrawal = api.post(
        f"/api/goals/{created['id']}/contributions", json={"amount": "-1"}
    )
    zero = api.post(f"/api/goals/{created['id']}/contributions", json={"amount": "0"})
    no_target = api.post("/api/goals", json={"name": "X", "target_amount": "0"})
    blank = api.post("/api/goals", json={"name": "  ", "target_amount": "1"})

    assert [r.status_code for r in (withdrawal, zero, no_target, blank)] == [422] * 4
    assert api.get("/api/goals/999999").status_code == 404
    missing = api.post("/api/goals/999999/contributions", json={"amount": "1"})
    assert missing.status_code == 404


# AI settings


def test_ai_settings_default_to_the_environment(api: TestClient) -> None:
    current = ok(api.get("/api/settings/ai"))

    assert current["overrides"] == {
        "llm_provider": None,
        "openrouter_model": None,
        "llamacpp_model": None,
        "confidence_threshold": None,
    }
    assert current["effective"]["llm_provider"] == "none"
    assert Decimal(current["effective"]["confidence_threshold"]) == Decimal("0.8")
    assert current["ai_enabled"] is False


def test_update_ai_settings(api: TestClient) -> None:
    body = {"openrouter_model": "openai/gpt-4o-mini", "confidence_threshold": "0.6"}

    updated = ok(api.put("/api/settings/ai", json=body))
    current = ok(api.get("/api/settings/ai"))

    assert current == updated
    assert updated["overrides"]["openrouter_model"] == "openai/gpt-4o-mini"
    assert updated["effective"]["openrouter_model"] == "openai/gpt-4o-mini"
    assert Decimal(updated["effective"]["confidence_threshold"]) == Decimal("0.6")
    assert updated["effective"]["llm_provider"] == "none"
    assert updated["ai_enabled"] is False


@pytest.mark.parametrize(
    "body",
    [
        {"confidence_threshold": "1.5"},
        {"llm_provider": "other"},
        {"openrouter_model": "x" * 201},
    ],
)
def test_invalid_ai_settings(api: TestClient, body: dict[str, Any]) -> None:
    assert api.put("/api/settings/ai", json=body).status_code == 422


# OpenAPI


def test_operation_ids_are_unique() -> None:
    operations = [
        operation["operationId"]
        for path in app.openapi()["paths"].values()
        for operation in path.values()
    ]

    assert len(operations) == len(set(operations))


def test_frontend_schema_is_up_to_date() -> None:
    if not OPENAPI_FILE.exists():
        pytest.skip("Only in the full repository")

    committed = OPENAPI_FILE.read_text(encoding="utf-8")

    # Regenerate: `python -m bank_poc.cli openapi --output <file>`, then
    # `pnpm generate:api` in the frontend
    assert json.loads(committed) == json.loads(openapi_json())
    assert committed == openapi_json()
