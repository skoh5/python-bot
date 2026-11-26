"""Data models shared across crawler, repository, and downstream modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

PREFERENCE_SCORES: dict[str, float] = {
    "like": 1.0,
    "interested": 0.5,
    "watched": 0.0,
    "dislike": -1.0,
}


def utc_now_naive() -> datetime:
    """Return current UTC timestamp without tzinfo for DuckDB TIMESTAMP columns."""
    return datetime.now(UTC).replace(tzinfo=None)


@dataclass(frozen=True, slots=True)
class RankingEntry:
    """Single Top 10 ranking record collected for a date/week and category."""

    rank_date: date
    category: str
    rank: int
    content_id: str
    title: str
    flixpatrol_url: str | None = None
    points: int | None = None
    cumulative_weeks: int | None = None
    genres: str | None = None
    crawled_at: datetime = field(default_factory=utc_now_naive)


@dataclass(frozen=True, slots=True)
class UserPreference:
    """Slack user preference feedback for a content item."""

    user_id: str
    content_id: str
    preference: str
    score: float
    source_date: date | None = None
    updated_at: datetime = field(default_factory=utc_now_naive)


@dataclass(frozen=True, slots=True)
class SaveSummary:
    """Summary of a daily/weekly snapshot persistence operation."""

    rank_date: date
    contents_upserted: int
    rankings_upserted: int
    counts_by_category: dict[str, int]
