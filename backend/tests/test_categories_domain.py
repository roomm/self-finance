"""Categorization domain: rule matching, assignments and redaction."""

from dataclasses import dataclass
from decimal import Decimal

import pytest

from bank_poc.domain.categories import (
    Category,
    CategoryKind,
    CategoryRule,
    CategorySource,
    RuleField,
    RuleMatchType,
    RuleSet,
    TransactionCategory,
    leaf_categories,
    normalize_text,
    to_confidence,
)
from bank_poc.domain.errors import InvalidRuleError
from bank_poc.domain.privacy import Redactor

THRESHOLD = Decimal("0.8")


@dataclass
class Tx:
    """The fields a rule looks at."""

    description: str
    counterparty: str | None = None


def rule(
    pattern: str,
    match_type: RuleMatchType = RuleMatchType.CONTAINS,
    *,
    field: RuleField = RuleField.DESCRIPTION,
    priority: int = 100,
    category_id: int = 1,
    id: int = 1,
    is_active: bool = True,
) -> CategoryRule:
    created = CategoryRule.create(
        category_id=category_id,
        field=field,
        match_type=match_type,
        pattern=pattern,
        priority=priority,
    )
    created.id = id
    created.is_active = is_active
    return created


def matches(r: CategoryRule, description: str, counterparty: str | None = None) -> bool:
    return r.matches(Tx(description, counterparty))  # type: ignore[arg-type]


def test_normalize_text_ignores_case_accents_and_spaces() -> None:
    assert normalize_text("  Comisión   RETIRADA\tÑandú ") == "comision retirada nandu"


@pytest.mark.parametrize(
    ("pattern", "description", "expected"),
    [
        ("mercadona", "COMPRA TARJ. 5402XXXXXXXX0014 MERCADONA ESPLUGUES", True),
        ("COMISIÓN", "COMISION RETIRADA EFECTIVO", True),
        ("Nómina", "NOMINA DE EMPRESA", True),
        ("BON  PREU", "SUPERMERCAT BON PREU S170", True),
        ("LIDL", "ALDI ESPLUGUES", False),
    ],
)
def test_contains_rule(pattern: str, description: str, expected: bool) -> None:
    assert matches(rule(pattern), description) is expected


def test_exact_rule_matches_the_whole_text() -> None:
    exact = rule("Pago Bizum", RuleMatchType.EXACT)

    assert matches(exact, "PAGO   BIZUM")
    assert not matches(exact, "PAGO BIZUM A JUAN")


@pytest.mark.parametrize(
    ("pattern", "description", "expected"),
    [
        (r"^NOMINA\b", "NÓMINA DICIEMBRE", True),
        (r"^NOMINA\b", "PAGO NOMINA", False),
        (r"\bZARA\b", "ZARA-ESPLUGUES DE", True),
        (r"\bZARA\b", "COMPRA EN ZARAGOZA", False),
        (r"\bH(?: ?& ?| )M\b", "COMPRA TARJ. 5402XXXXXXXX4017 H M-Barcelona", True),
        (r"\bH(?: ?& ?| )M\b", "H&M ONLINE", True),
        (r"\bH(?: ?& ?| )M\b", "HM HOSPITALES", False),
        (r"\bPULL ?(?:&|AND)? ?BEAR\b", "PULL AND BEAR-ESPLUGES DE L", True),
        (r"\bPULL ?(?:&|AND)? ?BEAR\b", "PullandBear.com-Arteixo", True),
        (r"\bPULL ?(?:&|AND)? ?BEAR\b", "PULL&BEAR", True),
        (r"cuota \d+", "PRESTAMOS ADEUDO CUOTA 12", True),
        # Escapes keep their meaning: \D is "not a digit"
        (r"^\D+$", "SOLO LETRAS", True),
        (r"^\D+$", "CUOTA 12", False),
    ],
)
def test_regex_rule(pattern: str, description: str, expected: bool) -> None:
    assert matches(rule(pattern, RuleMatchType.REGEX), description) is expected


def test_counterparty_rule() -> None:
    by_counterparty = rule("amazon", field=RuleField.COUNTERPARTY)

    assert matches(by_counterparty, "ADEUDO RECIBO", counterparty="Amazon EU SARL")
    assert not matches(by_counterparty, "AMAZON", counterparty=None)


@pytest.mark.parametrize(
    ("pattern", "match_type"),
    [
        ("   ", RuleMatchType.CONTAINS),
        ("x" * 501, RuleMatchType.CONTAINS),
        ("(unclosed", RuleMatchType.REGEX),
    ],
)
def test_invalid_rules_are_rejected(pattern: str, match_type: RuleMatchType) -> None:
    with pytest.raises(InvalidRuleError):
        rule(pattern, match_type)


def test_invalid_stored_regex_never_matches() -> None:
    stored = CategoryRule(1, RuleField.DESCRIPTION, RuleMatchType.REGEX, "(bad")

    assert not matches(stored, "(bad")


def test_create_strips_the_pattern() -> None:
    assert rule("  MERCADONA ").pattern == "MERCADONA"


def test_rule_set_uses_priority_then_age() -> None:
    generic = rule("SEGUROS", priority=150, category_id=1, id=1)
    health = rule("ADESLAS", priority=100, category_id=2, id=3)
    older = rule("SEGUROS ADESLAS", priority=100, category_id=3, id=2)
    inactive = rule("SEGUROS", priority=1, category_id=4, id=4, is_active=False)
    rules = RuleSet([generic, health, older, inactive])

    assert len(rules) == 3
    assert rules.match(Tx("SEGUROS ADESLAS SA")) is older  # type: ignore[arg-type]
    assert rules.match(Tx("ADESLAS")) is health  # type: ignore[arg-type]
    assert rules.match(Tx("SEGUROS OCCIDENT")) is generic  # type: ignore[arg-type]
    assert rules.match(Tx("MERCADONA")) is None  # type: ignore[arg-type]


def test_category_path_and_leaves() -> None:
    food = Category("Alimentación", CategoryKind.EXPENSE)
    market = Category("Supermercado", CategoryKind.EXPENSE, parent=food)
    other = Category("Otros", CategoryKind.EXPENSE)

    assert market.path == "Alimentación > Supermercado"
    assert leaf_categories([food, market, other]) == [market, other]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.95, "0.950"), (1.7, "1.000"), (-0.2, "0.000"), (0.12345, "0.123")],
)
def test_to_confidence(value: float, expected: str) -> None:
    assert to_confidence(value) == Decimal(expected)


def test_ai_suggestion_review_and_confirmation() -> None:
    low = TransactionCategory.by_ai(1, 5, 0.42)
    high = TransactionCategory.by_ai(2, 5, 0.9)

    assert low.source == CategorySource.AI
    assert low.needs_review(THRESHOLD)
    assert not high.needs_review(THRESHOLD)
    assert low.replaceable_by_rule

    low.confirm()
    assert not low.needs_review(THRESHOLD)
    assert not low.replaceable_by_rule


def test_correcting_to_another_category_makes_it_manual() -> None:
    assignment = TransactionCategory.by_ai(1, 5, 0.42)

    assignment.correct(7)

    assert assignment.category_id == 7
    assert assignment.source == CategorySource.MANUAL
    assert assignment.confidence is None
    assert assignment.confirmed


def test_correcting_to_the_same_category_confirms_it() -> None:
    assignment = TransactionCategory.by_ai(1, 5, 0.42)

    assignment.correct(5)

    assert assignment.source == CategorySource.AI
    assert assignment.confidence == Decimal("0.420")
    assert assignment.confirmed


def test_assigning_a_rule_replaces_the_suggestion() -> None:
    assignment = TransactionCategory.by_ai(1, 5, 0.42)
    new_rule = rule("BIZUM", category_id=9)

    assignment.assign_rule(new_rule)

    assert assignment.category_id == 9
    assert assignment.source == CategorySource.RULE
    assert assignment.rule is new_rule
    assert assignment.confidence is None
    assert not assignment.confirmed


def test_manual_assignment_is_confirmed() -> None:
    manual = TransactionCategory.manual(1, 3)

    assert manual.confirmed
    assert not manual.replaceable_by_rule
    assert not manual.needs_review(THRESHOLD)


def test_redactor_masks_ibans_numbers_and_terms() -> None:
    redact = Redactor(["Pérez Gómez", "  ", "Ana"])

    text = redact(
        "TRANSFERENCIA A ES91 2100 0418 4502 0005 1332 DE ANA PEREZ GOMEZ "
        "COMPRA TARJ. 5402XXXXXXXX0014 MERCADONA REF 12345678 CUOTA 12"
    )

    assert text == (
        "TRANSFERENCIA A [IBAN] DE [TITULAR] [TITULAR] "
        "COMPRA TARJ. [NUM] MERCADONA REF [NUM] CUOTA 12"
    )


def test_redactor_masks_compact_ibans_and_keeps_short_numbers() -> None:
    redact = Redactor()

    assert redact("TRASPASO A ES9121000418450200051332") == "TRASPASO A [IBAN]"
    assert redact("PAGO 30.11 IMPORTE 1234") == "PAGO 30.11 IMPORTE 1234"
    assert redact("Ana   y Luis") == "Ana y Luis"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A ES91 2100 0418 4502 0005 1332 PAGO ALQUILER", "A [IBAN] PAGO ALQUILER"),
        ("DE GB33 BUKB 2020 1555 5555 55 FIN", "DE [IBAN] FIN"),
        ("ES91 2100 0418 4502 0005 13 DE", "[IBAN] DE"),
    ],
)
def test_redactor_keeps_the_words_around_an_iban(text: str, expected: str) -> None:
    assert Redactor()(text) == expected
