"""Unit tests for the DuckDB connection and repository layer."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime

import duckdb
import pytest

from netflix_bot.crawler.models import RankingEntry, UserPreference
from netflix_bot.db.connection import create_connection, init_schema
from netflix_bot.db.repository import NetflixRepository
from netflix_bot.exceptions import RepositoryError


@pytest.fixture
def db_conn() -> Iterator[duckdb.DuckDBPyConnection]:
    conn = create_connection(":memory:")
    init_schema(conn)
    try:
        yield conn
    finally:
        conn.close()


def _make_entries(
    rank_date: date,
    *,
    crawled_at: datetime,
    movie_title: str = "Uprising",
    movie_points: int = 10,
) -> list[RankingEntry]:
    return [
        RankingEntry(
            rank_date=rank_date,
            category="movies",
            rank=1,
            content_id="uprising",
            title=movie_title,
            flixpatrol_url="https://flixpatrol.com/title/uprising/",
            points=movie_points,
            cumulative_weeks=3,
            crawled_at=crawled_at,
        ),
        RankingEntry(
            rank_date=rank_date,
            category="tv_shows",
            rank=1,
            content_id="squid-game",
            title="Squid Game",
            flixpatrol_url="https://flixpatrol.com/title/squid-game/",
            points=10,
            crawled_at=crawled_at,
        ),
    ]


def test_init_schema_creates_expected_tables(db_conn: duckdb.DuckDBPyConnection) -> None:
    tables = {row[0] for row in db_conn.execute("SHOW TABLES").fetchall()}
    assert {"contents", "daily_rankings", "user_preferences"}.issubset(tables)


def test_save_daily_snapshot_is_idempotent(db_conn: duckdb.DuckDBPyConnection) -> None:
    repo = NetflixRepository(db_conn)
    target_date = date(2026, 11, 18)

    first_summary = repo.save_daily_snapshot(
        _make_entries(target_date, crawled_at=datetime(2026, 11, 19, 1, 0, 0))
    )
    assert first_summary.contents_upserted == 2
    assert first_summary.rankings_upserted == 2
    assert first_summary.counts_by_category == {"movies": 1, "tv_shows": 1}

    # Re-save same date with updated title and points — must upsert without duplicates.
    second_summary = repo.save_daily_snapshot(
        _make_entries(
            target_date,
            crawled_at=datetime(2026, 11, 19, 2, 0, 0),
            movie_title="Uprising (Updated)",
            movie_points=99,
        )
    )
    assert second_summary.rankings_upserted == 2

    rankings_count = db_conn.execute("SELECT COUNT(*) FROM daily_rankings").fetchone()[0]
    contents_count = db_conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0]
    assert rankings_count == 2
    assert contents_count == 2

    grouped = repo.get_rankings_by_date(target_date)
    assert set(grouped.keys()) == {"movies", "tv_shows"}
    assert grouped["movies"][0].title == "Uprising (Updated)"
    assert grouped["movies"][0].points == 99
    assert grouped["movies"][0].cumulative_weeks == 3
    assert grouped["movies"][0].flixpatrol_url == "https://flixpatrol.com/title/uprising/"
    assert repo.get_latest_rank_date() == target_date


def test_get_recent_rankings_filters_window(db_conn: duckdb.DuckDBPyConnection) -> None:
    repo = NetflixRepository(db_conn)
    repo.save_daily_snapshot(
        _make_entries(date(2026, 11, 1), crawled_at=datetime(2026, 11, 2, 0, 0, 0))
    )
    repo.save_daily_snapshot(
        _make_entries(date(2026, 11, 17), crawled_at=datetime(2026, 11, 18, 0, 0, 0))
    )
    repo.save_daily_snapshot(
        _make_entries(date(2026, 11, 18), crawled_at=datetime(2026, 11, 19, 0, 0, 0))
    )

    recent = repo.get_recent_rankings(end_date=date(2026, 11, 18), days=7)
    assert {item.rank_date for item in recent} == {date(2026, 11, 17), date(2026, 11, 18)}
    assert len(recent) == 4


def test_upsert_and_query_user_preferences(db_conn: duckdb.DuckDBPyConnection) -> None:
    repo = NetflixRepository(db_conn)
    repo.upsert_user_preference(
        UserPreference(
            user_id="U123",
            content_id="squid-game",
            preference="interested",
            score=0.5,
            source_date=date(2026, 11, 18),
            updated_at=datetime(2026, 11, 19, 1, 0, 0),
        )
    )
    repo.upsert_user_preference(
        UserPreference(
            user_id="U123",
            content_id="squid-game",
            preference="like",
            score=1.0,
            source_date=date(2026, 11, 19),
            updated_at=datetime(2026, 11, 19, 2, 0, 0),
        )
    )
    repo.upsert_user_preference(
        UserPreference(
            user_id="U999",
            content_id="uprising",
            preference="dislike",
            score=-1.0,
            source_date=date(2026, 11, 19),
            updated_at=datetime(2026, 11, 19, 3, 0, 0),
        )
    )

    all_prefs = repo.get_user_preferences()
    assert len(all_prefs) == 2

    u123_prefs = repo.get_user_preferences(user_id="U123")
    assert len(u123_prefs) == 1
    assert u123_prefs[0].preference == "like"
    assert u123_prefs[0].score == 1.0


def test_save_daily_snapshot_validation_errors(db_conn: duckdb.DuckDBPyConnection) -> None:
    repo = NetflixRepository(db_conn)

    with pytest.raises(RepositoryError, match="empty"):
        repo.save_daily_snapshot([])

    mixed = [
        RankingEntry(
            rank_date=date(2026, 11, 17),
            category="movies",
            rank=1,
            content_id="a",
            title="A",
        ),
        RankingEntry(
            rank_date=date(2026, 11, 18),
            category="movies",
            rank=1,
            content_id="b",
            title="B",
        ),
    ]
    with pytest.raises(RepositoryError, match="single rank_date"):
        repo.save_daily_snapshot(mixed)
