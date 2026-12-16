from collections.abc import Sequence

from bank_poc.application.ports.unit_of_work import UnitOfWork
from bank_poc.domain.banking import SyncRun


class ListSyncRuns:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, limit: int = 20) -> Sequence[SyncRun]:
        """Most recent runs first."""
        with self._uow as uow:
            return uow.sync_runs.list_recent(limit)
