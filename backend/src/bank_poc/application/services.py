"""Operations shared by several use cases. Callers own the commit."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

from bank_poc.application.ports.bank_gateway import AuthorizedSession
from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import (
    Account,
    BankSession,
    BankTransactionRecord,
    Transaction,
    dedup_hash,
)
from bank_poc.domain.categories import CategoryRule, TransactionCategory


@dataclass
class UpsertStats:
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    removed: int = 0
    skipped: int = 0
    # Inserted entities; their ids are available once committed
    new: list[Transaction] = field(default_factory=list)


def save_authorized_session(
    uow: UnitOfWork, data: AuthorizedSession, now: datetime
) -> BankSession:
    """Upsert a consent and link its accounts (matched by identification hash).

    Account `uid`s change on every new consent, so existing accounts are updated
    in place and keep their transactions.
    """
    bank_session = uow.bank_sessions.get_by_session_id(data.session_id)
    if bank_session is None:
        bank_session = BankSession.authorized(
            data.session_id,
            aspsp_name=data.aspsp_name,
            aspsp_country=data.aspsp_country,
            valid_until=data.valid_until,
            now=now,
        )
        uow.bank_sessions.add(bank_session)
    else:
        bank_session.renew(
            aspsp_name=data.aspsp_name,
            aspsp_country=data.aspsp_country,
            valid_until=data.valid_until,
            now=now,
        )

    for resource in data.accounts:
        account = uow.accounts.get_by_identification_hash(resource.identification_hash)
        if account is None:
            account = Account(
                identification_hash=resource.identification_hash,
                uid=resource.uid,
                currency=resource.currency,
            )
            uow.accounts.add(account)
        account.reconnect(
            bank_session,
            uid=resource.uid,
            currency=resource.currency,
            iban=resource.iban,
            name=resource.name,
            product=resource.product,
            cash_account_type=resource.cash_account_type,
        )
    return bank_session


def upsert_transactions(
    uow: UnitOfWork,
    account: Account,
    records: Iterable[BankTransactionRecord],
    *,
    remove_stale_pending: bool = False,
    remove_stale_pending_since: date | None = None,
) -> UpsertStats:
    """Insert new transactions and update changed ones (e.g. pending -> booked).

    With `remove_stale_pending`, pending transactions of the account that were not
    returned by the bank (from `remove_stale_pending_since` on) are deleted: they
    were cancelled or booked under a different reference.
    """
    stats = UpsertStats()
    incoming: dict[str, BankTransactionRecord] = {}
    for record in records:
        stats.fetched += 1
        if record.is_discarded:
            stats.skipped += 1
            continue
        incoming[dedup_hash(account.identification_hash, record)] = record

    existing = uow.transactions.find_by_dedup_hashes(list(incoming))
    for hash_, record in incoming.items():
        transaction = existing.get(hash_)
        if transaction is None:
            transaction = Transaction.from_record(account.id, hash_, record)
            uow.transactions.add(transaction)
            stats.new.append(transaction)
            stats.inserted += 1
        elif transaction.update_from(record):
            stats.updated += 1

    if remove_stale_pending:
        for transaction in uow.transactions.pending_for_account(
            account.id, since=remove_stale_pending_since
        ):
            if transaction.dedup_hash not in incoming:
                uow.transactions.delete(transaction)
                stats.removed += 1
    return stats


def apply_rule(uow: UnitOfWork, rule: CategoryRule) -> int:
    """Categorize with `rule` the matching transactions it may change.

    Those are uncategorized transactions and unconfirmed AI suggestions; other
    rules and categories set or confirmed by the user are kept. Returns how
    many transactions it categorized.
    """
    applied = 0
    for transaction in uow.transactions.list_uncategorized():
        if rule.matches(transaction):
            uow.transaction_categories.add(
                TransactionCategory.by_rule(transaction.id, rule)
            )
            applied += 1

    suggestions = uow.transaction_categories.list_unconfirmed_ai()
    transactions = uow.transactions.get_many([a.transaction_id for a in suggestions])
    for assignment in suggestions:
        transaction = transactions.get(assignment.transaction_id)
        if (
            transaction is not None
            and assignment.replaceable_by_rule
            and rule.matches(transaction)
        ):
            assignment.assign_rule(rule)
            applied += 1
    return applied
