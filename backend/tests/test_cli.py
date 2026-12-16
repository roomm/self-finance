import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from bank_poc import cli
from bank_poc.domain.banking import (
    Account,
    BankSessionStatus,
    Transaction,
    TransactionStatus,
)
from bank_poc.infrastructure.persistence.models import (
    AccountModel,
    BankSessionModel,
    TransactionModel,
)
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from tests.fake_bank import IBAN_MAIN, IBAN_SAVINGS, make_tx, session_payload
from tests.fakes import FakeClassifier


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


class ClosableClassifier(FakeClassifier):
    closed = False

    def close(self) -> None:
        self.closed = True


def seed_transactions(session_factory: sessionmaker[Session]) -> None:
    uow = SqlAlchemyUnitOfWork(session_factory)
    with uow:
        account = Account(identification_hash="hash-c", uid="uid-c", currency="EUR")
        uow.accounts.add(account)
        uow.commit()
        for index, description in enumerate(
            ["COMPRA TARJ. MERCADONA", "XYZ 1", "XYZ 2"]
        ):
            uow.transactions.add(
                Transaction(
                    account_id=account.id,
                    dedup_hash=f"cli-{index}",
                    status=TransactionStatus.BOOKED,
                    amount=Decimal("-5"),
                    currency="EUR",
                    raw={},
                    description=description,
                )
            )
        uow.commit()


def test_categorize_applies_the_seeded_rules(
    session_factory: sessionmaker[Session], capsys: pytest.CaptureFixture[str]
) -> None:
    seed_transactions(session_factory)

    cli.main(["categorize"])

    assert capsys.readouterr().out == "1 categorized by rules\n"


def test_categorize_with_ai(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_transactions(session_factory)
    classifier = ClosableClassifier()
    monkeypatch.setattr(cli, "create_classifier", lambda settings: classifier)

    cli.main(["categorize", "--ai", "--limit", "1"])

    assert capsys.readouterr().out == (
        "1 categorized by rules\n0 categorized by AI, 0 to review\n"
    )
    assert [len(call["items"]) for call in classifier.calls] == [1]
    assert classifier.closed


def test_categorize_reports_ai_errors(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_transactions(session_factory)
    classifier = ClosableClassifier(fail_on_call=0)
    monkeypatch.setattr(cli, "create_classifier", lambda settings: classifier)

    with pytest.raises(SystemExit) as raised:
        cli.main(["categorize", "--ai"])

    assert raised.value.code == 1
    assert "AI stopped early: model unavailable" in capsys.readouterr().out
    assert classifier.closed


def test_categorize_with_ai_requires_a_provider() -> None:
    with pytest.raises(SystemExit, match="LLM_PROVIDER"):
        cli.main(["categorize", "--ai"])


@pytest.mark.parametrize("limit", ["0", "-3", "x"])
def test_categorize_limit_must_be_positive(limit: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["categorize", "--ai", "--limit", limit])
