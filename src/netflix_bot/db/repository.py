"""DuckDB repository for contents, daily rankings, and user preferences."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta

import duckdb

from netflix_bot.crawler.models import RankingEntry, SaveSummary, UserPreference
from netflix_bot.exceptions import RepositoryError

logger = logging.getLogger(__name__)

_UPSERT_CONTENT_SQL = """
INSERT INTO contents (
    content_id,
    title,
    category,
    flixpatrol_url,
    genres,
    created_at,
    updated_at
)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (content_id) DO UPDATE SET
    title = excluded.title,
    category = excluded.category,
    flixpatrol_url = COALESCE(excluded.flixpatrol_url, contents.flixpatrol_url),
    genres = COALESCE(excluded.genres, contents.genres),
    updated_at = excluded.updated_at
"""

_UPSERT_RANKING_SQL = """
INSERT INTO daily_rankings (
    rank_date,
    category,
    rank,
    content_id,
    title,
    points,
    cumulative_weeks,
    crawled_at
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (rank_date, category, rank) DO UPDATE SET
    content_id = excluded.content_id,
    title = excluded.title,
    points = excluded.points,
    cumulative_weeks = excluded.cumulative_weeks,
    crawled_at = excluded.crawled_at
"""

_UPSERT_PREFERENCE_SQL = """
INSERT INTO user_preferences (
    user_id,
    content_id,
    preference,
    score,
    source_date,
    updated_at
)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (user_id, content_id) DO UPDATE SET
    preference = excluded.preference,
    score = excluded.score,
    source_date = excluded.source_date,
    updated_at = excluded.updated_at
"""


class NetflixRepository:
    """Data access layer backed by DuckDB."""

    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self._conn = conn

    def save_daily_snapshot(self, entries: Sequence[RankingEntry]) -> SaveSummary:
        """Persist contents and rankings atomically with idempotent upserts."""
        if not entries:
            raise RepositoryError("Cannot save an empty ranking snapshot")

        rank_dates = {entry.rank_date for entry in entries}
        if len(rank_dates) != 1:
            raise RepositoryError(
                f"Expected entries for a single rank_date, got: {sorted(rank_dates)}"
            )
        rank_date = next(iter(rank_dates))

        unique_contents: dict[str, RankingEntry] = {}
        counts_by_category: dict[str, int] = defaultdict(int)
        for entry in entries:
            unique_contents[entry.content_id] = entry
            counts_by_category[entry.category] += 1

        content_rows = [
            (
                item.content_id,
                item.title,
                item.category,
                item.flixpatrol_url,
                item.genres,
                item.crawled_at,
                item.crawled_at,
            )
            for item in unique_contents.values()
        ]
        ranking_rows = [
            (
                item.rank_date,
                item.category,
                item.rank,
                item.content_id,
                item.title,
                item.points,
                item.cumulative_weeks,
                item.crawled_at,
            )
            for item in entries
        ]

        try:
            self._conn.execute("BEGIN TRANSACTION")
            self._conn.executemany(_UPSERT_CONTENT_SQL, content_rows)
            self._conn.executemany(_UPSERT_RANKING_SQL, ranking_rows)
            self._conn.execute("COMMIT")
        except Exception as exc:
            logger.exception("Failed to save snapshot for %s", rank_date)
            try:
                self._conn.execute("ROLLBACK")
            except Exception:
                logger.exception("Failed to rollback DuckDB transaction for %s", rank_date)
            raise RepositoryError(f"Failed to save snapshot for {rank_date}") from exc

        summary = SaveSummary(
            rank_date=rank_date,
            contents_upserted=len(content_rows),
            rankings_upserted=len(ranking_rows),
            counts_by_category=dict(counts_by_category),
        )
        logger.info(
            "Saved ranking snapshot for %s: contents=%d, rankings=%d, categories=%s",
            summary.rank_date,
            summary.contents_upserted,
            summary.rankings_upserted,
            summary.counts_by_category,
        )
        return summary

    def get_latest_rank_date(self) -> date | None:
        """Return the most recent rank_date stored in daily_rankings."""
        try:
            row = self._conn.execute("SELECT MAX(rank_date) FROM daily_rankings").fetchone()
        except Exception as exc:
            logger.exception("Failed to query latest rank_date")
            raise RepositoryError("Failed to query latest rank_date") from exc
        return row[0] if row else None

    def get_rankings_by_date(self, rank_date: date) -> dict[str, list[RankingEntry]]:
        """Retrieve Top 10 rankings for a specific date/week grouped by category."""
        sql = """
        SELECT
            r.rank_date,
            r.category,
            r.rank,
            r.content_id,
            r.title,
            c.flixpatrol_url,
            r.points,
            r.cumulative_weeks,
            c.genres,
            r.crawled_at
        FROM daily_rankings AS r
        LEFT JOIN contents AS c
            ON r.content_id = c.content_id
        WHERE r.rank_date = ?
        ORDER BY r.category ASC, r.rank ASC
        """
        try:
            rows = self._conn.execute(sql, [rank_date]).fetchall()
        except Exception as exc:
            logger.exception("Failed to query rankings for %s", rank_date)
            raise RepositoryError(f"Failed to query rankings for {rank_date}") from exc

        grouped: dict[str, list[RankingEntry]] = defaultdict(list)
        for row in rows:
            entry = RankingEntry(
                rank_date=row[0],
                category=row[1],
                rank=row[2],
                content_id=row[3],
                title=row[4],
                flixpatrol_url=row[5],
                points=row[6],
                cumulative_weeks=row[7],
                genres=row[8],
                crawled_at=row[9],
            )
            grouped[entry.category].append(entry)
        return dict(grouped)

    def get_recent_rankings(self, end_date: date, days: int = 14) -> list[RankingEntry]:
        """Retrieve rankings within [end_date - days + 1, end_date]."""
        if days < 1:
            raise RepositoryError(f"days must be >= 1, got {days}")

        start_date = end_date - timedelta(days=days - 1)
        sql = """
        SELECT
            r.rank_date,
            r.category,
            r.rank,
            r.content_id,
            r.title,
            c.flixpatrol_url,
            r.points,
            r.cumulative_weeks,
            c.genres,
            r.crawled_at
        FROM daily_rankings AS r
        LEFT JOIN contents AS c
            ON r.content_id = c.content_id
        WHERE r.rank_date BETWEEN ? AND ?
        ORDER BY r.rank_date DESC, r.category ASC, r.rank ASC
        """
        try:
            rows = self._conn.execute(sql, [start_date, end_date]).fetchall()
        except Exception as exc:
            logger.exception(
                "Failed to query recent rankings (%s..%s)",
                start_date,
                end_date,
            )
            raise RepositoryError("Failed to query recent rankings") from exc

        return [
            RankingEntry(
                rank_date=row[0],
                category=row[1],
                rank=row[2],
                content_id=row[3],
                title=row[4],
                flixpatrol_url=row[5],
                points=row[6],
                cumulative_weeks=row[7],
                genres=row[8],
                crawled_at=row[9],
            )
            for row in rows
        ]

    def upsert_user_preference(self, preference: UserPreference) -> None:
        """Insert or update a user preference record."""
        try:
            self._conn.execute(
                _UPSERT_PREFERENCE_SQL,
                [
                    preference.user_id,
                    preference.content_id,
                    preference.preference,
                    preference.score,
                    preference.source_date,
                    preference.updated_at,
                ],
            )
            logger.info(
                "Upserted preference: user_id=%s, content_id=%s, preference=%s, score=%.2f",
                preference.user_id,
                preference.content_id,
                preference.preference,
                preference.score,
            )
        except Exception as exc:
            logger.exception(
                "Failed to upsert preference for user_id=%s, content_id=%s",
                preference.user_id,
                preference.content_id,
            )
            raise RepositoryError("Failed to upsert user preference") from exc

    def get_user_preferences(self, user_id: str | None = None) -> list[UserPreference]:
        """Retrieve user preferences, optionally filtered by Slack user_id."""
        try:
            if user_id is None:
                rows = self._conn.execute(
                    """
                    SELECT user_id, content_id, preference, score, source_date, updated_at
                    FROM user_preferences
                    ORDER BY updated_at DESC
                    """
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT user_id, content_id, preference, score, source_date, updated_at
                    FROM user_preferences
                    WHERE user_id = ?
                    ORDER BY updated_at DESC
                    """,
                    [user_id],
                ).fetchall()
        except Exception as exc:
            logger.exception("Failed to query user preferences")
            raise RepositoryError("Failed to query user preferences") from exc

        return [
            UserPreference(
                user_id=row[0],
                content_id=row[1],
                preference=row[2],
                score=row[3],
                source_date=row[4],
                updated_at=row[5],
            )
            for row in rows
        ]
