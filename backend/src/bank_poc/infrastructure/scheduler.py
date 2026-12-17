"""Daily background synchronization (APScheduler) with a catch-up run at startup."""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from bank_poc.application.use_cases.accounts import AccountUseCases
from bank_poc.composition import (
    build_sync,
    create_classifier,
    load_effective_settings,
)
from bank_poc.config import Settings
from bank_poc.infrastructure.enable_banking.client import (
    EnableBankingClient,
    EnableBankingError,
)
from bank_poc.infrastructure.enable_banking.gateway import EnableBankingGateway
from bank_poc.infrastructure.persistence import database
from bank_poc.infrastructure.persistence.unit_of_work import SqlAlchemyUnitOfWork

logger = logging.getLogger(__name__)

CATCH_UP_DELAY = timedelta(seconds=30)


def scheduled_sync(settings: Settings, *, catch_up: bool = False) -> None:
    uow = SqlAlchemyUnitOfWork(database.get_sessionmaker())
    accounts = AccountUseCases(uow, consent_warning_days=settings.consent_warning_days)
    if catch_up and not accounts.needs_sync_catch_up():
        logger.info("Last sync is recent, skipping catch-up")
        return
    settings = load_effective_settings(uow, settings)
    try:
        gateway = EnableBankingGateway(EnableBankingClient.from_settings(settings))
    except (EnableBankingError, OSError) as exc:
        logger.warning("Scheduled sync skipped: %s", exc)
        return
    classifier = create_classifier(settings)
    try:
        build_sync(uow, gateway, settings, classifier).sync_in_background()
    finally:
        gateway.close()
        if classifier is not None:
            classifier.close()


def create_scheduler(settings: Settings) -> BackgroundScheduler:
    timezone = ZoneInfo(settings.app_timezone)
    scheduler = BackgroundScheduler(timezone=timezone)
    scheduler.add_job(
        scheduled_sync,
        CronTrigger.from_crontab(settings.sync_cron, timezone=timezone),
        args=[settings],
        id="daily_sync",
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        scheduled_sync,
        "date",
        run_date=datetime.now(timezone) + CATCH_UP_DELAY,
        args=[settings],
        kwargs={"catch_up": True},
        id="catch_up_sync",
    )
    return scheduler
