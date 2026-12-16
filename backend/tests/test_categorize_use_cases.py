"""Categorization and review use cases with in-memory adapters."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from bank_poc.application.errors import (
    CategoryNotFoundError,
    NotCategorizedError,
    TransactionNotFoundError,
)
from bank_poc.application.ports.classifier import Suggestion
from bank_poc.application.use_cases.categorize_transactions import (
    CategorizationResult,
    CategorizeTransactions,
)
from bank_poc.application.use_cases.review_categories import (
    ConfirmCategory,
    CorrectCategory,
    ListCategories,
    ListReviewQueue,
    NewRule,
)
from bank_poc.application.use_cases.sync_accounts import SyncAccounts
from bank_poc.domain.banking import Account, Transaction
from bank_poc.domain.categories import (
    Category,
    CategoryKind,
    CategoryRule,
    CategorySource,
    RuleField,
    RuleMatchType,
    TransactionCategory,
)
from bank_poc.domain.errors import InvalidRuleError
from tests.fakes import (
    NOW,
    FakeClassifier,
    FakeGateway,
    InMemoryUnitOfWork,
    make_record,
)

THRESHOLD = Decimal("0.8")


@pytest.fixture
def uow() -> InMemoryUnitOfWork:
    return InMemoryUnitOfWork()


@pytest.fixture
def account(uow: InMemoryUnitOfWork) -> Account:
    return uow.add_account()


@pytest.fixture
def categories(uow: InMemoryUnitOfWork) -> dict[str, Category]:
    food = uow.add_category("Alimentación")
    income = uow.add_category("Ingresos", kind=CategoryKind.INCOME)
    return {
        "food": food,
        "market": uow.add_category("Supermercado", parent=food),
        "restaurant": uow.add_category("Restaurantes", parent=food),
        "salary": uow.add_category("Nómina", parent=income, kind=CategoryKind.INCOME),
        "income": income,
    }


def add_rule(
    uow: InMemoryUnitOfWork, category: Category, pattern: str, **kwargs: Any
) -> CategoryRule:
    kwargs.setdefault("field", RuleField.DESCRIPTION)
    kwargs.setdefault("match_type", RuleMatchType.CONTAINS)
    return uow.add_rule(category, pattern, **kwargs)


def categorizer(
    uow: InMemoryUnitOfWork,
    classifier: FakeClassifier | None = None,
    **kwargs: Any,
) -> CategorizeTransactions:
    kwargs.setdefault("confidence_threshold", THRESHOLD)
    return CategorizeTransactions(uow, classifier, **kwargs)


def assignment_of(
    uow: InMemoryUnitOfWork, transaction: Transaction
) -> TransactionCategory | None:
    return uow.transaction_categories.get(transaction.id)


def described(call: dict[str, Any]) -> list[str]:
    return [item.description for item in call["items"]]


# --- Rules and AI -----------------------------------------------------------


def test_rules_categorize_every_uncategorized_transaction(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    rule = add_rule(uow, categories["market"], "MERCADONA")
    add_rule(uow, categories["salary"], r"^NOMINA\b", match_type=RuleMatchType.REGEX)
    market = uow.add_transaction(account, "COMPRA TARJ. MERCADONA")
    salary = uow.add_transaction(account, "NÓMINA DICIEMBRE", "2000.00")
    other = uow.add_transaction(account, "BIZUM A JUAN")

    result = categorizer(uow).execute()

    assert result == CategorizationResult(by_rules=2)
    by_rule = assignment_of(uow, market)
    assert by_rule is not None
    assert (by_rule.category_id, by_rule.source) == (
        categories["market"].id,
        CategorySource.RULE,
    )
    assert by_rule.rule is rule
    assert not by_rule.confirmed
    salary_assignment = assignment_of(uow, salary)
    assert salary_assignment is not None
    assert salary_assignment.category_id == categories["salary"].id
    assert assignment_of(uow, other) is None


def test_existing_categories_are_kept(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    add_rule(uow, categories["market"], "MERCADONA")
    transaction = uow.add_transaction(account, "MERCADONA")
    uow.transaction_categories.add(
        TransactionCategory.manual(transaction.id, categories["restaurant"].id)
    )
    uow.store.commit()

    result = categorizer(uow).execute()

    assert result.by_rules == 0
    kept = assignment_of(uow, transaction)
    assert kept is not None
    assert kept.category_id == categories["restaurant"].id


def test_ai_classifies_what_no_rule_matched(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    add_rule(uow, categories["market"], "MERCADONA")
    uow.add_transaction(account, "MERCADONA")
    sure = uow.add_transaction(account, "BAR PEPE", booking_date=date(2026, 12, 2))
    unsure = uow.add_transaction(account, "TPV 123", booking_date=date(2026, 12, 3))
    unknown = uow.add_transaction(account, "???", booking_date=date(2026, 12, 4))
    classifier = FakeClassifier(
        answers={
            "BAR PEPE": (categories["restaurant"].id, "0.95"),
            "TPV 123": (categories["market"].id, "0.4"),
        }
    )

    result = categorizer(uow, classifier).execute()

    assert result == CategorizationResult(by_rules=1, by_ai=2, pending_review=1)
    [call] = classifier.calls
    # Newest first, only leaf categories as options
    assert described(call) == ["???", "TPV 123", "BAR PEPE"]
    assert {c.id for c in call["categories"]} == {
        categories["market"].id,
        categories["restaurant"].id,
        categories["salary"].id,
    }
    restaurant = next(
        c for c in call["categories"] if c.id == categories["restaurant"].id
    )
    assert restaurant.path == "Alimentación > Restaurantes"
    assert restaurant.kind == CategoryKind.EXPENSE
    ai = assignment_of(uow, sure)
    assert ai is not None
    assert (ai.source, ai.confidence, ai.confirmed) == (
        CategorySource.AI,
        Decimal("0.950"),
        False,
    )
    low = assignment_of(uow, unsure)
    assert low is not None
    assert low.needs_review(THRESHOLD)
    assert assignment_of(uow, unknown) is None


def test_ai_items_are_redacted(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    uow.add_transaction(
        account, "TRANSFERENCIA DE JUAN PÉREZ ES9121000418450200051332", "50.00"
    )
    classifier = FakeClassifier()

    categorizer(uow, classifier, redact_terms=["Juan Pérez"]).execute()

    [item] = classifier.calls[0]["items"]
    assert item.description == "TRANSFERENCIA DE [TITULAR] [IBAN]"
    assert (item.ref, item.amount, item.currency, item.date) == (
        1,
        Decimal("50.00"),
        "EUR",
        date(2026, 12, 1),
    )


def test_ai_is_sent_in_batches_with_local_refs(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    for day in range(1, 6):
        uow.add_transaction(account, f"TX {day}", booking_date=date(2026, 12, day))
    classifier = FakeClassifier(
        answers={f"TX {day}": (categories["market"].id, "0.9") for day in range(1, 6)}
    )

    result = categorizer(uow, classifier, batch_size=2).execute()

    assert result.by_ai == 5
    assert [described(c) for c in classifier.calls] == [
        ["TX 5", "TX 4"],
        ["TX 3", "TX 2"],
        ["TX 1"],
    ]
    assert [[i.ref for i in c["items"]] for c in classifier.calls] == [
        [1, 2],
        [1, 2],
        [1],
    ]


def test_invalid_suggestions_are_ignored(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    first = uow.add_transaction(account, "A", booking_date=date(2026, 12, 2))
    second = uow.add_transaction(account, "B", booking_date=date(2026, 12, 1))
    classifier = FakeClassifier(
        answers={"A": (categories["market"].id, "0.9")},
        extra=[
            # Repeated ref, unknown ref, non-leaf and unknown categories
            Suggestion(1, categories["restaurant"].id, Decimal("0.99")),
            Suggestion(3, categories["market"].id, Decimal("0.99")),
            Suggestion(2, categories["food"].id, Decimal("0.99")),
            Suggestion(2, 999, Decimal("0.99")),
        ],
    )

    result = categorizer(uow, classifier).execute()

    assert result.by_ai == 1
    kept = assignment_of(uow, first)
    assert kept is not None
    assert kept.category_id == categories["market"].id
    assert assignment_of(uow, second) is None


def test_classifier_error_stops_and_keeps_previous_batches(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    for day in range(1, 4):
        uow.add_transaction(account, f"TX {day}", booking_date=date(2026, 12, day))
    classifier = FakeClassifier(
        answers={f"TX {day}": (categories["market"].id, "0.5") for day in range(1, 4)},
        fail_on_call=1,
    )

    result = categorizer(uow, classifier, batch_size=1).execute()

    assert result == CategorizationResult(
        by_ai=1, pending_review=1, ai_error="model unavailable"
    )
    assert len(classifier.calls) == 2
    assert len(uow.store.all(TransactionCategory)) == 1


def test_ai_ids_and_limit_restrict_the_ai(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    uow.add_transaction(account, "OLD", booking_date=date(2026, 1, 1))
    new = [
        uow.add_transaction(account, f"NEW {d}", booking_date=date(2026, 12, d))
        for d in (1, 2, 3)
    ]
    classifier = FakeClassifier()

    categorizer(uow, classifier).execute(ai_ids=[t.id for t in new], ai_limit=2)
    categorizer(uow, classifier).execute(ai_ids=[])
    categorizer(uow, classifier).execute(ai_limit=1)

    assert [described(c) for c in classifier.calls] == [
        ["NEW 3", "NEW 2"],
        ["NEW 3"],
    ]


def test_rules_still_run_without_ai(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    add_rule(uow, categories["market"], "LIDL")
    uow.add_transaction(account, "LIDL")
    uow.add_transaction(account, "OTRO")
    classifier = FakeClassifier()

    disabled = categorizer(uow, classifier).execute(use_ai=False)
    no_classifier = categorizer(uow)

    assert disabled == CategorizationResult(by_rules=1)
    assert classifier.calls == []
    assert not no_classifier.ai_enabled
    assert no_classifier.execute() == CategorizationResult()


def test_nothing_pending_skips_the_classifier(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    classifier = FakeClassifier()

    assert categorizer(uow, classifier).execute() == CategorizationResult()
    assert classifier.calls == []


def test_examples_are_recent_confirmed_redacted_and_unique(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    def confirmed(description: str, category: Category) -> None:
        transaction = uow.add_transaction(account, description)
        uow.transaction_categories.add(
            TransactionCategory.manual(transaction.id, category.id)
        )
        uow.store.commit()

    confirmed("CAFE CENTRAL", categories["restaurant"])
    confirmed("Café   central", categories["restaurant"])
    confirmed("SUPER ANA", categories["market"])
    # Not a leaf category: never shown to the model
    confirmed("COMIDA", categories["food"])
    suggestion = uow.add_transaction(account, "UNCONFIRMED")
    uow.transaction_categories.add(
        TransactionCategory.by_ai(suggestion.id, categories["market"].id, 0.99)
    )
    uow.store.commit()
    uow.add_transaction(account, "PENDING")
    classifier = FakeClassifier()

    categorizer(uow, classifier, redact_terms=["Ana"], example_count=2).execute()

    examples = classifier.calls[0]["examples"]
    assert [(e.description, e.category_id) for e in examples] == [
        ("SUPER [TITULAR]", categories["market"].id),
        ("Café central", categories["restaurant"].id),
    ]
    assert examples[0].amount == Decimal("-10.00")


def test_examples_can_be_disabled(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    done = uow.add_transaction(account, "DONE")
    uow.transaction_categories.add(
        TransactionCategory.manual(done.id, categories["market"].id)
    )
    uow.store.commit()
    uow.add_transaction(account, "PENDING")
    classifier = FakeClassifier()

    categorizer(uow, classifier, example_count=0).execute()

    assert classifier.calls[0]["examples"] == []


# --- Sync hook --------------------------------------------------------------


class RecordingCategorizer:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.error = error

    def execute(self, **kwargs: Any) -> CategorizationResult:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return CategorizationResult()


def run_sync(
    uow: InMemoryUnitOfWork, categorizer: RecordingCategorizer
) -> list[Transaction]:
    gateway = FakeGateway()
    gateway.transactions["uid-main"] = [
        make_record("1", "-12.50"),
        make_record("2", "1500.00"),
    ]
    SyncAccounts(
        uow,
        gateway,
        overlap_days=7,
        categorizer=categorizer,  # type: ignore[arg-type]
        clock=lambda: NOW,
    ).execute()
    return uow.store.all(Transaction)


def test_sync_sends_new_transactions_to_the_categorizer(
    uow: InMemoryUnitOfWork, account: Account
) -> None:
    hook = RecordingCategorizer()

    inserted = run_sync(uow, hook)
    run_sync(uow, hook)

    assert [sorted(c["ai_ids"]) for c in hook.calls] == [
        sorted(t.id for t in inserted),
        [],
    ]


def test_categorizer_failure_does_not_break_the_sync(
    uow: InMemoryUnitOfWork, account: Account
) -> None:
    hook = RecordingCategorizer(RuntimeError("boom"))

    inserted = run_sync(uow, hook)

    assert len(inserted) == 2
    assert len(hook.calls) == 1


# --- Review -----------------------------------------------------------------


def suggest(
    uow: InMemoryUnitOfWork,
    transaction: Transaction,
    category: Category,
    confidence: str,
) -> TransactionCategory:
    assignment = TransactionCategory.by_ai(
        transaction.id, category.id, Decimal(confidence)
    )
    uow.transaction_categories.add(assignment)
    uow.store.commit()
    return assignment


def test_list_categories_sorted_by_path(
    uow: InMemoryUnitOfWork, categories: dict[str, Category]
) -> None:
    paths = [c.path for c in ListCategories(uow).execute()]

    assert paths == [
        "Alimentación",
        "Alimentación > Restaurantes",
        "Alimentación > Supermercado",
        "Ingresos",
        "Ingresos > Nómina",
    ]


def test_review_queue_lists_low_confidence_newest_first(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    market = categories["market"]
    old = uow.add_transaction(account, "OLD", booking_date=date(2026, 11, 1))
    new = uow.add_transaction(account, "NEW", booking_date=date(2026, 12, 1))
    pending = uow.add_transaction(account, "PDNG", booking_date=None)
    sure = uow.add_transaction(account, "SURE")
    confirmed = uow.add_transaction(account, "CONFIRMED")
    for transaction in (old, new, pending):
        suggest(uow, transaction, market, "0.5")
    suggest(uow, sure, market, "0.8")
    suggest(uow, confirmed, market, "0.1").confirm()
    uow.store.commit()
    queue = ListReviewQueue(uow, confidence_threshold=THRESHOLD)

    first = queue.execute(limit=2)
    second = queue.execute(limit=2, offset=2)

    assert first.total == second.total == 3
    assert [i.description for i in first.items] == ["PDNG", "NEW"]
    assert [i.description for i in second.items] == ["OLD"]
    item = first.items[1]
    assert (item.transaction_id, item.category_path, item.confidence) == (
        new.id,
        "Alimentación > Supermercado",
        Decimal("0.500"),
    )
    assert (item.amount, item.currency, item.booking_date) == (
        Decimal("-10.00"),
        "EUR",
        date(2026, 12, 1),
    )


def test_confirm_category(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    transaction = uow.add_transaction(account, "TPV")
    suggest(uow, transaction, categories["market"], "0.5")

    result = ConfirmCategory(uow).execute(transaction.id)

    assert result.confirmed
    assert result.source == CategorySource.AI
    assert result.category_path == "Alimentación > Supermercado"
    stored = assignment_of(uow, transaction)
    assert stored is not None
    assert stored.confirmed


def test_confirm_errors(uow: InMemoryUnitOfWork, account: Account) -> None:
    transaction = uow.add_transaction(account, "TPV")

    with pytest.raises(TransactionNotFoundError):
        ConfirmCategory(uow).execute(999)
    with pytest.raises(NotCategorizedError):
        ConfirmCategory(uow).execute(transaction.id)


def test_correct_uncategorized_transaction(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    transaction = uow.add_transaction(account, "TPV")

    result = CorrectCategory(uow).execute(transaction.id, categories["market"].id)

    assert result.rule_id is None
    assert result.applied_count == 0
    assert (result.assignment.source, result.assignment.confirmed) == (
        CategorySource.MANUAL,
        True,
    )
    stored = assignment_of(uow, transaction)
    assert stored is not None
    assert stored.category_id == categories["market"].id


def test_correct_suggestion(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    transaction = uow.add_transaction(account, "TPV")
    suggest(uow, transaction, categories["market"], "0.5")

    result = CorrectCategory(uow).execute(transaction.id, categories["restaurant"].id)

    assert result.assignment.category_id == categories["restaurant"].id
    assert result.assignment.source == CategorySource.MANUAL
    assert result.assignment.confidence is None


def test_correct_with_rule_applies_it(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    market, restaurant = categories["market"], categories["restaurant"]
    other_rule = add_rule(uow, market, "MANGO")
    target = uow.add_transaction(account, "BAR PACO 1")
    uncategorized = uow.add_transaction(account, "BAR PACO 2")
    suggestion = uow.add_transaction(account, "bar paco 3")
    suggest(uow, suggestion, market, "0.9")
    confirmed = uow.add_transaction(account, "BAR PACO 4")
    suggest(uow, confirmed, market, "0.9").confirm()
    by_other_rule = uow.add_transaction(account, "BAR PACO MANGO")
    uow.transaction_categories.add(
        TransactionCategory.by_rule(by_other_rule.id, other_rule)
    )
    unrelated = uow.add_transaction(account, "LIDL")
    uow.store.commit()

    result = CorrectCategory(uow).execute(
        target.id, restaurant.id, rule=NewRule("bar paco", priority=50)
    )

    assert result.applied_count == 2
    [new_rule] = [r for r in uow.store.all(CategoryRule) if r.id == result.rule_id]
    assert (new_rule.pattern, new_rule.priority, new_rule.category_id) == (
        "bar paco",
        50,
        restaurant.id,
    )

    def category_of(transaction: Transaction) -> tuple[int, CategorySource] | None:
        assignment = assignment_of(uow, transaction)
        return (
            None if assignment is None else (assignment.category_id, assignment.source)
        )

    assert category_of(target) == (restaurant.id, CategorySource.MANUAL)
    assert category_of(uncategorized) == (restaurant.id, CategorySource.RULE)
    assert category_of(suggestion) == (restaurant.id, CategorySource.RULE)
    assert category_of(confirmed) == (market.id, CategorySource.AI)
    assert category_of(by_other_rule) == (market.id, CategorySource.RULE)
    assert category_of(unrelated) is None
    replaced = assignment_of(uow, suggestion)
    assert replaced is not None
    assert replaced.rule is new_rule


def test_correct_errors(
    uow: InMemoryUnitOfWork, account: Account, categories: dict[str, Category]
) -> None:
    transaction = uow.add_transaction(account, "TPV")
    correct = CorrectCategory(uow)

    with pytest.raises(TransactionNotFoundError):
        correct.execute(999, categories["market"].id)
    with pytest.raises(CategoryNotFoundError):
        correct.execute(transaction.id, 999)
    with pytest.raises(InvalidRuleError):
        correct.execute(
            transaction.id,
            categories["market"].id,
            rule=NewRule("(", match_type=RuleMatchType.REGEX),
        )

    # Nothing was saved by the failed attempts
    assert assignment_of(uow, transaction) is None
    assert uow.store.all(CategoryRule) == []
