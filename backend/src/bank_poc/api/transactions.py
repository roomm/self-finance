"""Search and export transactions."""

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from bank_poc.api.deps import ExportTransactionsDep, ListTransactionsDep
from bank_poc.api.schemas import TransactionOut, transaction_out
from bank_poc.application.use_cases.transactions import (
    TEXT_FILTER_MAX_LENGTH,
    TransactionFilters,
    TransactionView,
)

router = APIRouter(prefix="/api", tags=["transactions"])

CSV_COLUMNS = (
    "id",
    "account_id",
    "status",
    "booking_date",
    "value_date",
    "amount",
    "currency",
    "description",
    "counterparty",
    "balance_after",
    "category",
    "category_kind",
    "category_source",
    "category_confirmed",
)
# Spreadsheets run cells starting with these as formulas
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class TransactionPageOut(BaseModel):
    total: int
    items: list[TransactionOut]


def transaction_filters(
    date_from: date | None = None,
    date_to: date | None = None,
    account_id: int | None = None,
    category_id: Annotated[
        int | None, Query(description="Includes its subcategories")
    ] = None,
    uncategorized: bool = False,
    min_amount: Annotated[
        Decimal | None, Query(description="Signed: negative for debits")
    ] = None,
    max_amount: Decimal | None = None,
    text: Annotated[
        str | None,
        Query(
            max_length=TEXT_FILTER_MAX_LENGTH,
            description="Found in the description or the counterparty",
        ),
    ] = None,
) -> TransactionFilters:
    return TransactionFilters(
        date_from=date_from,
        date_to=date_to,
        account_id=account_id,
        category_id=category_id,
        uncategorized=uncategorized,
        min_amount=min_amount,
        max_amount=max_amount,
        text=text,
    )


FiltersDep = Annotated[TransactionFilters, Depends(transaction_filters)]


@router.get("/transactions")
def list_transactions(
    filters: FiltersDep,
    list_page: ListTransactionsDep,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> TransactionPageOut:
    """Transactions matching the filters, newest first."""
    page = list_page.execute(filters, limit=limit, offset=offset)
    return TransactionPageOut(
        total=page.total, items=[transaction_out(view) for view in page.items]
    )


def _text(value: str | None) -> str:
    if value and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value or ""


def _optional(value: object) -> str:
    return "" if value is None else str(value)


def _csv_row(view: TransactionView) -> list[str]:
    category = view.category
    return [
        str(view.id),
        str(view.account_id),
        view.status,
        _optional(view.booking_date),
        _optional(view.value_date),
        str(view.amount),
        view.currency,
        _text(view.description),
        _text(view.counterparty),
        _optional(view.balance_after),
        _text(category.path) if category else "",
        category.kind if category else "",
        category.source if category else "",
        ("true" if category.confirmed else "false") if category else "",
    ]


def transactions_csv(views: list[TransactionView]) -> str:
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    writer.writerows(_csv_row(view) for view in views)
    return output.getvalue()


@router.get(
    "/transactions/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export_transactions(filters: FiltersDep, export: ExportTransactionsDep) -> Response:
    """Every transaction matching the filters as CSV (UTF-8 with BOM)."""
    content = transactions_csv(export.execute(filters))
    return Response(
        content=content.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="transactions.csv"'},
    )
