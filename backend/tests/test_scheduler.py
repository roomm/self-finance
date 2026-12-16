from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from sqlalchemy.orm import Session, sessionmaker

from bank_poc.config import Settings
from bank_poc.domain.banking import SyncRun
from bank_poc.infrastructure import scheduler
from bank_poc.infrastructure.enable_banking.client import EnableBankingClient
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork
from bank_poc.infrastructure.scheduler import create_scheduler, scheduled_sync


def test_scheduler_jobs() -> None:
    jobs = create_scheduler(Settings(sync_cron="30 6 * * *"))

    daily = jobs.get_job("daily_sync")
    catch_up = jobs.get_job("catch_up_sync")
    assert daily is not None and catch_up is not None
    assert isinstance(daily.trigger, CronTrigger)
    assert str(daily.trigger.timezone) == "Europe/Madrid"
    assert "hour='6'" in str(daily.trigger) and "minute='30'" in str(daily.trigger)
    assert daily.max_instances == 1
    assert isinstance(catch_up.trigger, DateTrigger)
    assert catch_up.kwargs == {"catch_up": True}


@pytest.fixture
def scheduler_db(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> sessionmaker[Session]:
    monkeypatch.setattr(scheduler.database, "get_sessionmaker", lambda: session_factory)
    return session_factory


def test_catch_up_is_skipped_after_a_recent_sync(
    scheduler_db: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    finished = datetime.now(UTC) - timedelta(hours=1)
    with SqlAlchemyUnitOfWork(scheduler_db) as uow:
        run = SyncRun(account_id=None, started_at=finished)
        run.succeed(fetched=0, inserted=0, now=finished)
        uow.sync_runs.add(run)
        uow.commit()

    def fail(_settings: Settings) -> EnableBankingClient:
        raise AssertionError("the bank must not be called")

    monkeypatch.setattr(scheduler.EnableBankingClient, "from_settings", fail)
    caplog.set_level("INFO")

    scheduled_sync(Settings(), catch_up=True)

    assert "Last sync is recent" in caplog.text


def test_scheduled_sync_without_bank_configuration(
    scheduler_db: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    scheduled_sync(Settings(enable_banking_app_id=""), catch_up=True)

    assert "Scheduled sync skipped" in caplog.text


def test_scheduled_sync_runs_and_closes_the_client(
    scheduler_db: sessionmaker[Session],
    bank_client: EnableBankingClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    closed: list[bool] = []
    monkeypatch.setattr(bank_client, "close", lambda: closed.append(True))
    monkeypatch.setattr(
        scheduler.EnableBankingClient,
        "from_settings",
        lambda _settings: bank_client,  # pyright: ignore[reportUnknownLambdaType]
    )

    scheduled_sync(Settings())

    # No consent yet: the sync is skipped, but the client is always closed
    assert "Synchronization skipped" in caplog.text
    assert closed == [True]
