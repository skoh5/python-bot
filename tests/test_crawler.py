"""Unit tests for the FlixPatrol crawler and HTML parser."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from netflix_bot.crawler.flixpatrol import (
    FlixPatrolCrawler,
    build_top10_url,
    extract_content_id,
    parse_top10_html,
)
from netflix_bot.exceptions import CrawlFetchError, CrawlParseError

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "flixpatrol_south_korea_sample.html"


def test_build_top10_url_formats_iso_date() -> None:
    url = build_top10_url(date(2026, 11, 18))
    assert url == "https://flixpatrol.com/top10/netflix/south-korea/2026-11-18/"


def test_extract_content_id_prefers_title_slug_and_falls_back() -> None:
    assert (
        extract_content_id("Squid Game", "https://flixpatrol.com/title/squid-game/", "tv_shows")
        == "squid-game"
    )
    assert extract_content_id("Mission: Cross!", None, "movies") == "movies:mission-cross"
    assert extract_content_id("???", None, "movies") == "movies:unknown"


def test_parse_top10_html_from_fixture() -> None:
    html = FIXTURE_PATH.read_text(encoding="utf-8")
    target_date = date(2026, 11, 18)
    fixed_ts = datetime(2026, 11, 19, 0, 0, 0)

    entries = parse_top10_html(html, target_date, crawled_at=fixed_ts)

    assert len(entries) == 20
    movies = [e for e in entries if e.category == "movies"]
    tv_shows = [e for e in entries if e.category == "tv_shows"]

    assert len(movies) == 10
    assert len(tv_shows) == 10

    assert movies[0].rank == 1
    assert movies[0].title == "Uprising"
    assert movies[0].content_id == "uprising"
    assert movies[0].flixpatrol_url == "https://flixpatrol.com/title/uprising/"
    assert movies[0].points == 10
    assert movies[0].rank_date == target_date
    assert movies[0].crawled_at == fixed_ts

    assert tv_shows[0].rank == 1
    assert tv_shows[0].title == "Squid Game"
    assert tv_shows[0].content_id == "squid-game"
    assert tv_shows[9].rank == 10
    assert tv_shows[9].title == "Arcane"
    assert tv_shows[9].points == 1


def test_parse_top10_html_heading_fallback_without_section_ids() -> None:
    html = """
    <html><body>
      <section>
        <h2>Top Movies</h2>
        <table>
          <tbody>
            <tr><td>1</td><td><a href="/title/movie-a/">Movie A</a></td></tr>
            <tr><td>2</td><td>Movie B</td></tr>
          </tbody>
        </table>
      </section>
      <section>
        <h2>Top TV Shows</h2>
        <table>
          <tbody>
            <tr><td>1</td><td><a href="/title/show-a/">Show A</a></td><td>100</td></tr>
          </tbody>
        </table>
      </section>
    </body></html>
    """
    entries = parse_top10_html(html, date(2026, 11, 18))

    assert len(entries) == 3
    assert entries[0].category == "movies"
    assert entries[0].points is None
    assert entries[1].content_id == "movies:movie-b"
    assert entries[1].flixpatrol_url is None
    assert entries[2].category == "tv_shows"
    assert entries[2].points == 100


@pytest.mark.parametrize(
    "bad_html",
    [
        "",
        "   \n  ",
        "<html><body><p>No tables here</p></body></html>",
        (
            '<div id="netflix-1"><table><tbody>'
            "<tr><td>bad</td><td>No rank</td></tr>"
            "</tbody></table></div>"
        ),
    ],
)
def test_parse_top10_html_raises_parse_error_on_invalid_html(bad_html: str) -> None:
    with pytest.raises(CrawlParseError):
        parse_top10_html(bad_html, date(2026, 11, 18))


def test_parse_top10_html_raises_fetch_error_on_cloudflare_challenge() -> None:
    challenge_html = "<html><head><title>Just a moment...</title></head><body></body></html>"
    with pytest.raises(CrawlFetchError):
        parse_top10_html(challenge_html, date(2026, 11, 18))


def test_crawler_retries_on_503_and_succeeds() -> None:
    fixture_html = FIXTURE_PATH.read_text(encoding="utf-8")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url == httpx.URL(
            "https://flixpatrol.com/top10/netflix/south-korea/2026-11-18/"
        )
        if calls == 1:
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(200, text=fixture_html)

    crawler = FlixPatrolCrawler(
        max_retries=3,
        backoff_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    entries = crawler.crawl(date(2026, 11, 18))

    assert calls == 2
    assert len(entries) == 20


def test_crawler_fails_immediately_on_404_and_403_challenge() -> None:
    calls = 0

    def handler_404(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, text="Not Found")

    crawler_404 = FlixPatrolCrawler(
        max_retries=3,
        backoff_base_seconds=0.0,
        transport=httpx.MockTransport(handler_404),
    )
    with pytest.raises(CrawlFetchError, match="HTTP 404"):
        crawler_404.fetch_top10_html(date(2026, 11, 18))
    assert calls == 1

    calls_403 = 0

    def handler_403(request: httpx.Request) -> httpx.Response:
        nonlocal calls_403
        calls_403 += 1
        return httpx.Response(
            403,
            text="<html><head><title>Just a moment...</title></head></html>",
        )

    crawler_403 = FlixPatrolCrawler(
        max_retries=3,
        backoff_base_seconds=0.0,
        transport=httpx.MockTransport(handler_403),
    )
    with pytest.raises(CrawlFetchError, match="anti-bot"):
        crawler_403.fetch_top10_html(date(2026, 11, 18))
    assert calls_403 == 1


def test_crawler_exhausts_retries_on_transport_error() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectTimeout("timed out")

    crawler = FlixPatrolCrawler(
        max_retries=2,
        backoff_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(CrawlFetchError, match="after 2 attempts"):
        crawler.fetch_top10_html(date(2026, 11, 18))
    assert calls == 2
