"""Account balances over time, rebuilt from the amounts.

Only the newest balance the bank reports is reliable: Sabadell reports the
balance after each transaction relative to the start of each page of 20
transactions, except on the first page (the newest ones). So every balance is
the newest reported one minus the amounts after it.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bank_poc.domain.calendar import iter_months, month_end

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class BalanceEntry:
    account_id: int
    day: date
    # Signed: negative for debits
    amount: Decimal
    # As reported by the bank
    balance_after: Decimal | None


@dataclass(frozen=True)
class DayBalance:
    day: date
    balance: Decimal


def _day_balances(entries: list[BalanceEntry]) -> list[DayBalance]:
    # Balance after each entry, but for the opening balance (unknown until the
    # newest reported balance pins it)
    moved: list[Decimal] = []
    running = ZERO
    for entry in entries:
        running += entry.amount
        moved.append(running)
    reported = [
        (index, entry.balance_after)
        for index, entry in enumerate(entries)
        if entry.balance_after is not None
    ]
    opening = reported[-1][1] - moved[reported[-1][0]] if reported else ZERO
    closing: dict[date, Decimal] = {}
    for entry, total in zip(entries, moved, strict=True):
        closing[entry.day] = opening + total
    return [DayBalance(day, balance) for day, balance in closing.items()]


def closing_balances(
    entries: Iterable[BalanceEntry],
) -> dict[int, list[DayBalance]]:
    """Closing balance of every day with transactions, per account.

    `entries` must be in chronological order, from the first transaction.
    """
    by_account: dict[int, list[BalanceEntry]] = defaultdict(list)
    for entry in entries:
        by_account[entry.account_id].append(entry)
    return {
        account_id: _day_balances(account_entries)
        for account_id, account_entries in by_account.items()
    }


@dataclass(frozen=True)
class AccountBalance:
    account_id: int
    # None before the first transaction of the account
    balance: Decimal | None


@dataclass(frozen=True)
class MonthBalance:
    month: date
    accounts: list[AccountBalance]

    @property
    def total(self) -> Decimal:
        return sum((a.balance for a in self.accounts if a.balance is not None), ZERO)


def _balance_on(history: list[DayBalance], day: date) -> Decimal | None:
    index = bisect_right(history, day, key=lambda b: b.day)
    return history[index - 1].balance if index else None


def monthly_balances(
    entries: Iterable[BalanceEntry], first: date, last: date
) -> list[MonthBalance]:
    """Balance of every account at the end of every month from `first` to `last`.

    `entries` must be in chronological order, from the first transaction.
    """
    last_day = month_end(last)
    balances = {
        account_id: history
        for account_id, history in closing_balances(entries).items()
        if history[0].day <= last_day
    }
    months: list[MonthBalance] = []
    for month in iter_months(first, last):
        end = month_end(month)
        months.append(
            MonthBalance(
                month,
                [
                    AccountBalance(account_id, _balance_on(balances[account_id], end))
                    for account_id in sorted(balances)
                ],
            )
        )
    return months
