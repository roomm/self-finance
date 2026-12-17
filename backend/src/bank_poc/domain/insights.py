"""Saved AI-generated dashboard insights."""

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class SavedInsights:
    month: date
    summary: str
    recommendations: list[str]
    generated_at: datetime
