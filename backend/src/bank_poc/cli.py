"""Command line tools: `python -m bank_poc.cli {import-poc,sync,categorize,openapi}`."""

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
from bank_poc.composition import (
    build_categorizer,
    build_sync,
    create_classifier,
    load_effective_settings,
)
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
    uow = SqlAlchemyUnitOfWork(database.get_sessionmaker())
    settings = load_effective_settings(uow, get_settings())
    gateway = EnableBankingGateway(EnableBankingClient.from_settings(settings))
    classifier = create_classifier(settings)
    try:
        results = build_sync(uow, gateway, settings, classifier).execute()
    finally:
        gateway.close()
        if classifier is not None:
            classifier.close()
    for result in results:
        print(
            f"Account {result.account_id}: {result.status}, {result.fetched_count} "
            f"fetched, {result.inserted_count} new"
            + (f" - {result.error}" if result.error else "")
        )
    if any(result.error is not None for result in results):
        sys.exit(1)


def categorize(args: argparse.Namespace) -> None:
    uow = SqlAlchemyUnitOfWork(database.get_sessionmaker())
    settings = load_effective_settings(uow, get_settings())
    classifier = create_classifier(settings) if args.ai else None
    if args.ai and classifier is None:
        raise SystemExit("AI categorization is not configured (LLM_PROVIDER)")
    try:
        result = build_categorizer(uow, settings, classifier).execute(
            use_ai=args.ai, ai_limit=args.limit
        )
    finally:
        if classifier is not None:
            classifier.close()
    print(f"{result.by_rules} categorized by rules")
    if args.ai:
        print(f"{result.by_ai} categorized by AI, {result.pending_review} to review")
    if result.ai_error:
        print(f"AI stopped early: {result.ai_error}")
        sys.exit(1)


def openapi(args: argparse.Namespace) -> None:
    from bank_poc.main import openapi_json

    args.output.write_text(openapi_json(), encoding="utf-8", newline="\n")
    print(f"OpenAPI schema written to {args.output}")


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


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

    categorizer = commands.add_parser(
        "categorize",
        help="Apply the rules to uncategorized transactions (and the AI with --ai)",
    )
    categorizer.add_argument(
        "--ai", action="store_true", help="Also ask the AI for the rest"
    )
    categorizer.add_argument(
        "--limit",
        type=positive_int,
        default=200,
        help="Most transactions sent to the AI, newest first (default: 200)",
    )
    categorizer.set_defaults(handler=categorize)

    exporter = commands.add_parser("openapi", help="Write the OpenAPI schema (JSON)")
    exporter.add_argument("--output", type=Path, required=True)
    exporter.set_defaults(handler=openapi)

    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
