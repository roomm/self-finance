import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from bank_poc import cli
from bank_poc.domain.banking import BankSessionStatus
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankSessionModel,
    TransactionModel,
)
from tests.fake_bank import IBAN_MAIN, IBAN_SAVINGS, make_tx, session_payload


@pytest.fixture
def poc_files(tmp_path: Path) -> tuple[Path, Path]:
    session_file = tmp_path / "session.json"
    session_file.write_text(json.dumps(session_payload()), encoding="utf-8")
    transactions_file = tmp_path / "transactions.json"
    transactions = [
        make_tx("1", "10.00", own_iban=IBAN_SAVINGS),
        make_tx("2", "20.00", indicator="CRDT", own_iban=IBAN_SAVINGS),
        make_tx("3", "1.00", status="PDNG", own_iban=IBAN_SAVINGS),
        make_tx("4", "1.00", status="CNCL", own_iban=IBAN_SAVINGS),
    ]
    transactions_file.write_text(json.dumps(transactions), encoding="utf-8")
    return session_file, transactions_file


@pytest.fixture(autouse=True)
def use_test_database(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli.database, "get_sessionmaker", lambda: session_factory)


def transaction_ibans(session_factory: sessionmaker[Session]) -> list[str | None]:
    with session_factory() as db:
        ibans = {a.id: a.iban for a in db.scalars(select(AccountModel))}
        return [ibans[t.account_id] for t in db.scalars(select(TransactionModel))]


def run_import(files: tuple[Path, Path], *extra: str) -> None:
    session_file, transactions_file = files
    cli.main(
        [
            "import-poc",
            "--session",
            str(session_file),
            "--transactions",
            str(transactions_file),
            *extra,
        ]
    )


def test_import_poc_is_idempotent(
    poc_files: tuple[Path, Path],
    session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_import(poc_files)
    run_import(poc_files)

    output = capsys.readouterr().out
    assert "4 read, 3 inserted" in output
    assert "4 read, 0 inserted, 0 updated, 1 skipped" in output
    # Never print full account numbers
    assert IBAN_SAVINGS not in output
    assert IBAN_SAVINGS[-4:] in output
    with session_factory() as db:
        bank_session = db.scalars(select(BankSessionModel)).one()
        assert bank_session.status == BankSessionStatus.ACTIVE
    assert transaction_ibans(session_factory) == [IBAN_SAVINGS] * 3


def test_import_poc_with_explicit_account(
    poc_files: tuple[Path, Path], session_factory: sessionmaker[Session]
) -> None:
    run_import(poc_files, "--account-uid", "uid-main")

    assert set(transaction_ibans(session_factory)) == {IBAN_MAIN}


def test_import_poc_with_expired_session(
    poc_files: tuple[Path, Path], session_factory: sessionmaker[Session]
) -> None:
    expired = session_payload(valid_until=datetime.now(UTC) - timedelta(days=1))
    poc_files[0].write_text(json.dumps(expired), encoding="utf-8")

    run_import(poc_files)

    with session_factory() as db:
        assert (
            db.scalars(select(BankSessionModel.status)).one()
            == BankSessionStatus.EXPIRED
        )
        assert db.scalar(select(func.count()).select_from(TransactionModel)) == 3


def test_import_poc_unknown_account(poc_files: tuple[Path, Path]) -> None:
    with pytest.raises(SystemExit, match="uid-x"):
        run_import(poc_files, "--account-uid", "uid-x")
