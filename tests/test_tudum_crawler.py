"""Unit tests for the Netflix official Tudum Top 10 TSV crawler and parser."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from netflix_bot.crawler.tudum import (
    TudumCrawler,
    build_tudum_content_id,
    parse_tudum_tsv_lines,
)
from netflix_bot.exceptions import CrawlFetchError, CrawlParseError

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "tudum_countries_sample.tsv"


def test_build_tudum_content_id_normalizes_title() -> None:
    assert (
        build_tudum_content_id("The Devil's Plan: Season 3", "tv_shows")
        == "tv_shows:the-devil-s-plan-season-3"
    )
    assert build_tudum_content_id("???", "movies") == "movies:unknown"


def test_parse_tudum_tsv_selects_latest_week_for_kr() -> None:
    fixed_ts = datetime(2026, 11, 26, 10, 0, 0)
    with FIXTURE_PATH.open("r", encoding="utf-8", newline="") as handle:
        entries = parse_tudum_tsv_lines(handle, country_iso2="KR", crawled_at=fixed_ts)

    assert len(entries) == 20
    assert {item.rank_date for item in entries} == {date(2026, 11, 22)}

    movies = [item for item in entries if item.category == "movies"]
    tv_shows = [item for item in entries if item.category == "tv_shows"]
    assert len(movies) == 10
    assert len(tv_shows) == 10

    assert movies[0].rank == 1
    assert movies[0].title == "Possible Love"
    assert movies[0].cumulative_weeks == 3
    assert movies[0].content_id == "movies:possible-love"
    assert movies[0].crawled_at == fixed_ts

    assert tv_shows[0].rank == 1
    assert tv_shows[0].title == "The Blue Road: Limited Series"
    assert tv_shows[0].cumulative_weeks == 1
    assert tv_shows[1].title == "The Devil's Plan: Season 3"
    assert tv_shows[1].cumulative_weeks == 2


def test_parse_tudum_tsv_selects_latest_week_on_or_before_target_date() -> None:
    with FIXTURE_PATH.open("r", encoding="utf-8", newline="") as handle:
        entries = parse_tudum_tsv_lines(
            handle,
            country_iso2="KR",
            target_date=date(2026, 11, 20),
        )

    assert len(entries) == 2
    assert {item.rank_date for item in entries} == {date(2026, 11, 15)}
    assert {item.title for item in entries} == {
        "Previous Week Film",
        "Previous Week Show: Season 1",
    }


def test_parse_tudum_tsv_raises_on_missing_columns_or_no_matching_week() -> None:
    with pytest.raises(CrawlParseError, match="missing required columns"):
        parse_tudum_tsv_lines(["col_a\tcol_b\n", "1\t2\n"])

    with FIXTURE_PATH.open("r", encoding="utf-8", newline="") as handle:
        with pytest.raises(CrawlParseError, match="No Tudum Top 10 data"):
            parse_tudum_tsv_lines(handle, country_iso2="KR", target_date=date(2020, 1, 1))


def test_tudum_crawler_streams_and_retries_on_503() -> None:
    fixture_text = FIXTURE_PATH.read_text(encoding="utf-8")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="Temporary error")
        return httpx.Response(200, text=fixture_text)

    crawler = TudumCrawler(
        max_retries=3,
        backoff_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    entries = crawler.crawl()

    assert calls == 2
    assert len(entries) == 20
    assert entries[0].rank_date == date(2026, 11, 22)


def test_tudum_crawler_fails_immediately_on_404() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, text="Not Found")

    crawler = TudumCrawler(
        max_retries=3,
        backoff_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(CrawlFetchError, match="HTTP 404"):
        crawler.crawl()
    assert calls == 1
