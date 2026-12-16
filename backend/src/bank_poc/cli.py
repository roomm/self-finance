"""Command line tools: `python -m bank_poc.cli {import-poc,sync}`."""

import argparse
import json
import logging
import sys
from pathlib import Path

from bank_poc.application.errors import AccountNotFoundError
from bank_poc.application.use_cases.import_bank_data import (
    ImportBankSession,
    ImportTransactions,
)
from bank_poc.application.use_cases.sync_accounts import SyncAccounts
from bank_poc.config import get_settings
from bank_poc.infrastructure.enable_banking.client import EnableBankingClient
from bank_poc.infrastructure.enable_banking.gateway import (
    EnableBankingGateway,
    parse_authorized_session,
    parse_transaction,
)
from bank_poc.infrastructure.enable_banking.schemas import AuthorizeSessionResponse
from bank_poc.infrastructure.persistence import database
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork


def import_poc(args: argparse.Namespace) -> None:
    uow = SqlAlchemyUnitOfWork(database.get_sessionmaker())
    if args.session.exists():
        session = parse_authorized_session(
            AuthorizeSessionResponse.model_validate_json(
                args.session.read_text(encoding="utf-8")
            )
        )
        imported = ImportBankSession(uow).execute(session)
        print(
            f"Session imported ({imported.status}), {imported.account_count} accounts"
        )
    else:
        print(f"No session file at {args.session}, skipping")

    if not args.transactions.exists():
        print(f"No transactions file at {args.transactions}, skipping")
        return
    records = [
        parse_transaction(raw)
        for raw in json.loads(args.transactions.read_text(encoding="utf-8"))
    ]
    try:
        result = ImportTransactions(uow).execute(records, account_uid=args.account_uid)
    except AccountNotFoundError as exc:
        raise SystemExit(f"{exc} (--account-uid)") from exc
    stats = result.stats
    print(
        f"Account {result.masked_iban}: {stats.fetched} read, "
        f"{stats.inserted} inserted, {stats.updated} updated, "
        f"{stats.skipped} skipped"
    )


def sync(_args: argparse.Namespace) -> None:
    settings = get_settings()
    gateway = EnableBankingGateway(EnableBankingClient.from_settings(settings))
    uow = SqlAlchemyUnitOfWork(database.get_sessionmaker())
    try:
        results = SyncAccounts(
            uow, gateway, overlap_days=settings.sync_overlap_days
        ).execute()
    finally:
        gateway.close()
    for result in results:
        print(
            f"Account {result.account_id}: {result.status}, {result.fetched_count} "
            f"fetched, {result.inserted_count} new"
            + (f" - {result.error}" if result.error else "")
        )
    if any(result.error is not None for result in results):
        sys.exit(1)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    data_dir = Path(get_settings().data_dir)
    parser = argparse.ArgumentParser(prog="bank_poc.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    importer = commands.add_parser(
        "import-poc", help="Import session.json/transactions.json from the POC"
    )
    importer.add_argument("--session", type=Path, default=data_dir / "session.json")
    importer.add_argument(
        "--transactions", type=Path, default=data_dir / "transactions.json"
    )
    importer.add_argument(
        "--account-uid", help="Account of the transactions (default: auto-detect)"
    )
    importer.set_defaults(handler=import_poc)

    commands.add_parser("sync", help="Synchronize all accounts now").set_defaults(
        handler=sync
    )

    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
