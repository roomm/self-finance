"""Request and response types shared by the routers."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, PlainSerializer, PlainValidator, WithJsonSchema

from bank_poc.application.use_cases.transactions import TransactionView
from bank_poc.domain.banking import TransactionStatus
from bank_poc.domain.categories import Category, CategoryKind, CategorySource

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"


def _parse_month(value: object) -> date:
    # Python values (the use cases' first day of the month) or "YYYY-MM" strings
    if isinstance(value, date) and not isinstance(value, datetime) and value.day == 1:
        return value
    if isinstance(value, str) and re.fullmatch(MONTH_PATTERN, value):
        year, month = value.split("-")
        return date(int(year), int(month), 1)
    raise ValueError("Expected a month as YYYY-MM")


def _format_month(value: date) -> str:
    return f"{value.year:04d}-{value.month:02d}"


# A month as "YYYY-MM" (the first day of the month in the use cases)
Month = Annotated[
    date,
    PlainValidator(_parse_month),
    PlainSerializer(_format_month, return_type=str),
    WithJsonSchema(
        {"type": "string", "pattern": MONTH_PATTERN, "examples": ["2026-01"]}
    ),
]


class CategoryOut(BaseModel):
    id: int
    name: str
    path: str
    kind: CategoryKind
    parent_id: int | None


def category_out(category: Category) -> CategoryOut:
    return CategoryOut(
        id=category.id,
        name=category.name,
        path=category.path,
        kind=category.kind,
        parent_id=category.parent.id if category.parent is not None else None,
    )


class AssignedCategoryOut(BaseModel):
    id: int
    path: str
    kind: CategoryKind
    source: CategorySource
    confidence: Decimal | None
    confirmed: bool


class TransactionOut(BaseModel):
    id: int
    account_id: int
    status: TransactionStatus
    booking_date: date | None
    value_date: date | None
    amount: Decimal
    currency: str
    description: str
    counterparty: str | None
    balance_after: Decimal | None
    category: AssignedCategoryOut | None


def transaction_out(view: TransactionView) -> TransactionOut:
    return TransactionOut.model_validate(view, from_attributes=True)
