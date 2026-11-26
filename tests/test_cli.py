"""End-to-end CLI tests for Phase 1 crawl and show commands."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from netflix_bot.db.connection import create_connection
from netflix_bot.db.repository import NetflixRepository
from netflix_bot.main import main

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "tudum_countries_sample.tsv"


def test_cli_crawl_and_show_with_local_tudum_tsv(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "test_netflix.duckdb"
    crawl_args = [
        "crawl",
        "--tsv-file",
        str(FIXTURE_PATH),
        "--db-path",
        str(db_file),
    ]

    assert main(crawl_args) == 0
    # Re-run to verify idempotent upsert.
    assert main(crawl_args) == 0

    conn = create_connection(db_file)
    try:
        repo = NetflixRepository(conn)
        assert repo.get_latest_rank_date() == date(2026, 11, 22)
        grouped = repo.get_rankings_by_date(date(2026, 11, 22))
        assert len(grouped["movies"]) == 10
        assert len(grouped["tv_shows"]) == 10
        assert grouped["movies"][0].cumulative_weeks == 3
        total_rows = conn.execute("SELECT COUNT(*) FROM daily_rankings").fetchone()[0]
        assert total_rows == 20
    finally:
        conn.close()

    assert main(["show", "--db-path", str(db_file)]) == 0
    captured = capsys.readouterr()
    assert "2026-11-22" in captured.out
    assert "Possible Love" in captured.out
    assert "The Blue Road: Limited Series" in captured.out
