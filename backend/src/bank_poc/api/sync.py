"""Manual synchronization trigger and sync history."""

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status
from pydantic import BaseModel

from bank_poc.api.deps import ListSyncRunsDep, SyncAccountsDep
from bank_poc.application.errors import SyncAlreadyRunningError
from bank_poc.domain.banking import SyncStatus
from bank_poc.domain.errors import ConsentRequiredError

router = APIRouter(prefix="/api/sync", tags=["sync"])


class SyncAccepted(BaseModel):
    status: str = "started"


class SyncRunOut(BaseModel):
    id: int
    account_id: int | None
    started_at: datetime
    finished_at: datetime | None
    status: SyncStatus
    fetched_count: int
    inserted_count: int
    error: str | None


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def trigger_sync(
    sync_accounts: SyncAccountsDep, background: BackgroundTasks
) -> SyncAccepted:
    try:
        sync_accounts.ensure_can_start()
    except SyncAlreadyRunningError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A sync is already running"
        ) from exc
    except ConsentRequiredError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "No active bank consent: connect the bank first"
        ) from exc
    background.add_task(sync_accounts.run_in_background)
    return SyncAccepted()


@router.get("/runs")
def list_sync_runs(
    list_runs: ListSyncRunsDep, limit: int = Query(20, ge=1, le=200)
) -> list[SyncRunOut]:
    return [
        SyncRunOut.model_validate(run, from_attributes=True)
        for run in list_runs.execute(limit)
    ]
