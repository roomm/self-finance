import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response, status

from bank_poc.api import bank, categories, sync
from bank_poc.config import get_settings
from bank_poc.infrastructure.persistence import database
from bank_poc.infrastructure.scheduler import create_scheduler

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    scheduler = create_scheduler(settings) if settings.scheduler_enabled else None
    if scheduler is not None:
        scheduler.start()
        logger.info("Sync scheduler started (cron: %s)", settings.sync_cron)
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


app = FastAPI(title="Personal Finance API", lifespan=lifespan)
app.include_router(bank.router)
app.include_router(sync.router)
app.include_router(categories.router)


@app.get("/api/health")
def health(response: Response) -> dict[str, str]:
    database_ok = database.check_database()
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if database_ok else "degraded",
        "database": "ok" if database_ok else "unavailable",
    }
