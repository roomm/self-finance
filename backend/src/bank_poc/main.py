import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from bank_poc.api import (
    bank,
    budgets,
    categories,
    dashboard,
    goals,
    rules,
    settings,
    sync,
    transactions,
)
from bank_poc.application.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
)
from bank_poc.config import get_settings
from bank_poc.domain.errors import InvalidValueError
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


def _operation_id(route: APIRoute) -> str:
    # Route function names are unique across the routers
    return route.name


app = FastAPI(
    title="Personal Finance API",
    lifespan=lifespan,
    generate_unique_id_function=_operation_id,
)
for module in (
    bank,
    sync,
    categories,
    transactions,
    rules,
    dashboard,
    budgets,
    goals,
    settings,
):
    app.include_router(module.router)


def _error(status_code: int, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=status_code)


@app.exception_handler(NotFoundError)
async def not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
    return _error(status.HTTP_404_NOT_FOUND, exc)


@app.exception_handler(ConflictError)
async def conflict(_request: Request, exc: ConflictError) -> JSONResponse:
    return _error(status.HTTP_409_CONFLICT, exc)


@app.exception_handler(InvalidInputError)
@app.exception_handler(InvalidValueError)
async def invalid_input(_request: Request, exc: Exception) -> JSONResponse:
    return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, exc)


@app.get("/api/health")
def health(response: Response) -> dict[str, str]:
    database_ok = database.check_database()
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if database_ok else "degraded",
        "database": "ok" if database_ok else "unavailable",
    }


def openapi_json() -> str:
    """The OpenAPI document the frontend client is generated from."""
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
