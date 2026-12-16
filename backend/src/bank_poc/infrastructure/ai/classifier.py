"""Transaction classifier backed by an LLM provider."""

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bank_poc.application.ports.classifier import (
    CategoryOption,
    ClassificationExample,
    ClassificationItem,
    Suggestion,
)
from bank_poc.domain.categories import to_confidence
from bank_poc.infrastructure.ai.providers import LLMError, LLMProvider

SYSTEM_PROMPT = """\
You categorize personal bank transactions from a Spanish bank. Descriptions are \
in Spanish and may be abbreviated (e.g. "COMPRA TARJ." is a card purchase, \
"ADEUDO RECIBO" a direct debit, "BIZUM" an instant payment between people). \
Negative amounts are expenses and positive amounts are income or refunds.

Choose, for each transaction, the most specific category from the given list, \
using its id. Expense categories fit negative amounts and income categories fit \
positive ones. Masked values such as [NUM], [IBAN] or [TITULAR] are redacted data.

"confidence" is the probability (0 to 1) that the category is right: use low \
values when the description is ambiguous or generic (e.g. a Bizum or a transfer \
without a clear purpose). Answer with one result per transaction, using the \
transaction id."""


class _Result(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    category_id: int
    confidence: float = Field(allow_inf_nan=False)


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    results: list[_Result]


class LLMTransactionClassifier:
    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    @property
    def provider_name(self) -> str:
        return self._provider.name

    def close(self) -> None:
        self._provider.close()

    def classify(
        self,
        items: Sequence[ClassificationItem],
        *,
        categories: Sequence[CategoryOption],
        examples: Sequence[ClassificationExample] = (),
    ) -> list[Suggestion]:
        if not items or not categories:
            return []
        data = self._provider.complete_json(
            system=SYSTEM_PROMPT,
            user=build_prompt(items, categories, examples),
            schema=answer_schema(items, categories),
            schema_name="transaction_categories",
        )
        try:
            answer = _Answer.model_validate(data)
        except ValidationError as exc:
            raise LLMError(
                f"The model answer does not match the schema "
                f"({exc.error_count()} errors)"
            ) from exc
        return [
            Suggestion(result.id, result.category_id, to_confidence(result.confidence))
            for result in answer.results
        ]


def build_prompt(
    items: Sequence[ClassificationItem],
    categories: Sequence[CategoryOption],
    examples: Sequence[ClassificationExample],
) -> str:
    lines = ["Categories (id: name [kind]):"]
    lines += [f"{c.id}: {c.path} [{c.kind}]" for c in categories]
    if examples:
        lines += ["", "Transactions already categorized by the user:"]
        lines += [
            _json(
                {
                    "description": e.description,
                    "amount": _amount(e.amount),
                    "category_id": e.category_id,
                }
            )
            for e in examples
        ]
    lines += ["", "Transactions to categorize:"]
    lines += [
        _json(
            {
                "id": item.ref,
                "description": item.description,
                "amount": _amount(item.amount),
                "currency": item.currency,
                "date": item.date.isoformat() if item.date else None,
            }
        )
        for item in items
    ]
    return "\n".join(lines)


def answer_schema(
    items: Sequence[ClassificationItem], categories: Sequence[CategoryOption]
) -> dict[str, Any]:
    """Restricts the answer to the given transaction refs and category ids."""
    return {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "enum": [i.ref for i in items]},
                        "category_id": {
                            "type": "integer",
                            "enum": [c.id for c in categories],
                        },
                        "confidence": {"type": "number"},
                    },
                    "required": ["id", "category_id", "confidence"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["results"],
        "additionalProperties": False,
    }


def _amount(amount: Decimal) -> str:
    return format(amount, "f")


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False)
