from collections.abc import Callable
from datetime import UTC, date, datetime

Clock = Callable[[], datetime]
# The current day where the user lives
Today = Callable[[], date]


def utc_now() -> datetime:
    return datetime.now(UTC)
