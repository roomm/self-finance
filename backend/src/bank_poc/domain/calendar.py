"""Month arithmetic. A month is represented by the date of its first day."""

from collections.abc import Iterator
from datetime import date, timedelta


def month_start(day: date) -> date:
    return day.replace(day=1)


def add_months(month: date, count: int) -> date:
    """The first day of the month `count` months after (or before) `month`."""
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def month_end(month: date) -> date:
    return add_months(month, 1) - timedelta(days=1)


def months_between(first: date, last: date) -> int:
    """Months from `first`'s month to `last`'s month (0 for the same month)."""
    return (last.year - first.year) * 12 + last.month - first.month


def iter_months(first: date, last: date) -> Iterator[date]:
    """Every month from `first` to `last`, both included."""
    month = month_start(first)
    while month <= last:
        yield month
        month = add_months(month, 1)
