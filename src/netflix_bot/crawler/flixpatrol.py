"""FlixPatrol Netflix South Korea Top 10 HTTP client and HTML parser."""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from netflix_bot.crawler.models import RankingEntry, utc_now_naive
from netflix_bot.exceptions import CrawlFetchError, CrawlParseError

if TYPE_CHECKING:
    from netflix_bot.config import Settings

logger = logging.getLogger(__name__)

FLIXPATROL_BASE_URL = "https://flixpatrol.com"
DEFAULT_URL_TEMPLATE = (
    "https://flixpatrol.com/top10/netflix/south-korea/{target_date:%Y-%m-%d}/"
)
DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ko;q=0.8",
}

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_RANK_PATTERN = re.compile(r"^\s*(\d{1,2})\.?\s*$")
_INTEGER_PATTERN = re.compile(r"^\s*([\d,]+)\s*$")
_SLUG_CLEAN_PATTERN = re.compile(r"[^a-z0-9]+")

_SECTION_ID_TO_CATEGORY: dict[str, str] = {
    "netflix-1": "movies",
    "netflix-2": "tv_shows",
    "netflix-0": "overall",
}


def build_top10_url(
    target_date: date,
    url_template: str = DEFAULT_URL_TEMPLATE,
) -> str:
    """Build the FlixPatrol South Korea Top 10 URL for a given date."""
    return url_template.format(target_date=target_date)


def _is_anti_bot_challenge(html: str) -> bool:
    """Detect whether an HTML response is an anti-bot challenge page."""
    lowered = html.lower()
    markers = (
        "<title>just a moment...</title>",
        "cf-browser-verification",
        "challenge-platform",
        "attention required! | cloudflare",
    )
    return any(marker in lowered for marker in markers)


def _normalize_category(label: str) -> str | None:
    """Normalize a FlixPatrol section heading into a canonical category name."""
    lowered = label.strip().lower()
    if "tv show" in lowered or "tv-show" in lowered or "series" in lowered:
        return "tv_shows"
    if "movie" in lowered or "film" in lowered:
        return "movies"
    if "overall" in lowered or "top 10" in lowered:
        return "overall"
    return None


def extract_content_id(title: str, flixpatrol_url: str | None, category: str) -> str:
    """Derive a stable content_id from the FlixPatrol title URL slug or title fallback."""
    if flixpatrol_url:
        path_parts = [part for part in urlparse(flixpatrol_url).path.split("/") if part]
        if len(path_parts) >= 2 and path_parts[0].lower() == "title":
            slug = path_parts[1].strip().lower()
            if slug:
                return slug

    normalized_title = _SLUG_CLEAN_PATTERN.sub("-", title.strip().lower()).strip("-")
    if not normalized_title:
        normalized_title = "unknown"
    return f"{category}:{normalized_title}"


def _parse_points(cells: list[Tag], title_cell_index: int) -> int | None:
    """Extract an optional integer points value from cells after the title cell."""
    for cell in cells[title_cell_index + 1 :]:
        text = cell.get_text(" ", strip=True)
        match = _INTEGER_PATTERN.match(text)
        if match:
            try:
                return int(match.group(1).replace(",", ""))
            except ValueError:
                logger.warning("Failed to parse points integer from text: %r", text)
    return None


def _find_category_tables(soup: BeautifulSoup) -> list[tuple[str, Tag]]:
    """Locate (category, table) pairs inside a FlixPatrol Top 10 HTML document."""
    found: list[tuple[str, Tag]] = []
    seen_tables: set[int] = set()

    # Strategy 1: Known FlixPatrol section IDs (e.g., #netflix-1 movies, #netflix-2 tv_shows).
    for section_id, default_category in _SECTION_ID_TO_CATEGORY.items():
        container = soup.find(id=section_id)
        if not isinstance(container, Tag):
            continue
        table = container.find("table")
        if not isinstance(table, Tag) or id(table) in seen_tables:
            continue
        heading = container.find(["h2", "h3", "h4"])
        heading_category = (
            _normalize_category(heading.get_text(" ", strip=True))
            if isinstance(heading, Tag)
            else None
        )
        category = (
            heading_category if heading_category in {"movies", "tv_shows"} else default_category
        )
        found.append((category, table))
        seen_tables.add(id(table))

    if found:
        return found

    # Strategy 2: Headings followed by tables in sibling or parent card containers.
    for heading in soup.find_all(["h2", "h3", "h4"]):
        category = _normalize_category(heading.get_text(" ", strip=True))
        if category is None:
            continue

        table: Tag | None = None
        parent = heading.parent
        if isinstance(parent, Tag):
            candidate = parent.find("table")
            if isinstance(candidate, Tag):
                table = candidate
        if table is None:
            sibling_table = heading.find_next_sibling("table")
            if isinstance(sibling_table, Tag):
                table = sibling_table

        if table is not None and id(table) not in seen_tables:
            found.append((category, table))
            seen_tables.add(id(table))

    return found


def parse_top10_html(
    html: str,
    target_date: date,
    *,
    crawled_at: datetime | None = None,
) -> list[RankingEntry]:
    """Parse FlixPatrol South Korea Top 10 HTML into structured RankingEntry items."""
    if not html or not html.strip():
        logger.error("Received empty HTML document for %s", target_date)
        raise CrawlParseError(f"Empty HTML content for {target_date}")

    if _is_anti_bot_challenge(html):
        logger.error(
            "Anti-bot challenge page detected while parsing HTML for %s",
            target_date,
        )
        raise CrawlFetchError(
            "FlixPatrol returned an anti-bot challenge page instead of Top 10 HTML"
        )

    soup = BeautifulSoup(html, "lxml")
    category_tables = _find_category_tables(soup)
    if not category_tables:
        logger.error("No Top 10 ranking tables found in HTML for %s", target_date)
        raise CrawlParseError(f"No Top 10 ranking tables found for {target_date}")

    timestamp = crawled_at or utc_now_naive()
    entries: list[RankingEntry] = []
    counts_by_category: dict[str, int] = defaultdict(int)

    for category, table in category_tables:
        tbody = table.find("tbody")
        rows = tbody.find_all("tr") if isinstance(tbody, Tag) else table.find_all("tr")

        for row in rows:
            cells = row.find_all("td")
            if len(cells) < 2:
                continue

            rank_text = cells[0].get_text(" ", strip=True)
            rank_match = _RANK_PATTERN.match(rank_text)
            if not rank_match:
                logger.warning(
                    "Skipping row with non-numeric rank %r in category=%s",
                    rank_text,
                    category,
                )
                continue

            rank = int(rank_match.group(1))
            if not 1 <= rank <= 10:
                logger.warning(
                    "Skipping out-of-range rank %d in category=%s",
                    rank,
                    category,
                )
                continue

            title_link = row.find("a", href=re.compile(r"/title/"))
            if not isinstance(title_link, Tag):
                title_link = cells[1].find("a")

            if isinstance(title_link, Tag):
                title = title_link.get_text(" ", strip=True)
                raw_href = title_link.get("href")
                href = raw_href.strip() if isinstance(raw_href, str) and raw_href.strip() else None
                flixpatrol_url = urljoin(FLIXPATROL_BASE_URL, href) if href else None
                title_cell_index = next(
                    (idx for idx, cell in enumerate(cells) if title_link in cell.descendants),
                    1,
                )
            else:
                title = cells[1].get_text(" ", strip=True)
                flixpatrol_url = None
                title_cell_index = 1
                logger.warning(
                    "Missing title link for rank=%d in category=%s (title=%r)",
                    rank,
                    category,
                    title,
                )

            if not title:
                logger.warning(
                    "Skipping row with empty title for rank=%d in category=%s",
                    rank,
                    category,
                )
                continue

            points = _parse_points(cells, title_cell_index)
            content_id = extract_content_id(title, flixpatrol_url, category)

            entries.append(
                RankingEntry(
                    rank_date=target_date,
                    category=category,
                    rank=rank,
                    content_id=content_id,
                    title=title,
                    flixpatrol_url=flixpatrol_url,
                    points=points,
                    crawled_at=timestamp,
                )
            )
            counts_by_category[category] += 1

    if not entries:
        logger.error("Parsed 0 ranking entries from HTML for %s", target_date)
        raise CrawlParseError(f"Parsed 0 ranking entries for {target_date}")

    logger.info(
        "Parsed FlixPatrol HTML for %s: total=%d, categories=%s",
        target_date,
        len(entries),
        dict(counts_by_category),
    )
    return entries


class FlixPatrolCrawler:
    """HTTP crawler for FlixPatrol Netflix South Korea daily Top 10."""

    def __init__(
        self,
        *,
        url_template: str = DEFAULT_URL_TEMPLATE,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        backoff_base_seconds: float = 1.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url_template = url_template
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
        self._max_retries = max_retries
        self._backoff_base_seconds = backoff_base_seconds
        self._transport = transport

    def fetch_top10_html(self, target_date: date) -> str:
        """Fetch raw HTML for the specified date with retry and exponential backoff."""
        url = build_top10_url(target_date, self._url_template)
        logger.info("Fetching FlixPatrol Top 10: date=%s, url=%s", target_date, url)

        last_error: Exception | None = None
        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self._timeout,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            for attempt in range(1, self._max_retries + 1):
                try:
                    response = client.get(url)
                except httpx.HTTPError as exc:
                    last_error = exc
                    if attempt < self._max_retries:
                        wait_seconds = self._backoff_base_seconds * (2 ** (attempt - 1))
                        logger.warning(
                            "HTTP transport error on attempt %d/%d for %s: %s (retrying in %.1fs)",
                            attempt,
                            self._max_retries,
                            url,
                            exc,
                            wait_seconds,
                        )
                        time.sleep(wait_seconds)
                        continue
                    logger.exception(
                        "HTTP request failed after %d attempts for %s",
                        self._max_retries,
                        url,
                    )
                    raise CrawlFetchError(
                        f"Failed to fetch {url} after {self._max_retries} attempts"
                    ) from exc

                status_code = response.status_code
                if status_code == 200:
                    html = response.text
                    if _is_anti_bot_challenge(html):
                        logger.error(
                            "Received anti-bot challenge (HTTP 200) from FlixPatrol: url=%s",
                            url,
                        )
                        raise CrawlFetchError(
                            f"FlixPatrol returned an anti-bot challenge for {url}"
                        )
                    logger.info(
                        "Fetched FlixPatrol HTML successfully: date=%s, status=%d, bytes=%d",
                        target_date,
                        status_code,
                        len(html),
                    )
                    return html

                if status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                    wait_seconds = self._backoff_base_seconds * (2 ** (attempt - 1))
                    logger.warning(
                        "Retryable HTTP %d on attempt %d/%d for %s (retrying in %.1fs)",
                        status_code,
                        attempt,
                        self._max_retries,
                        url,
                        wait_seconds,
                    )
                    time.sleep(wait_seconds)
                    continue

                if status_code == 403 and _is_anti_bot_challenge(response.text):
                    logger.error(
                        "Blocked by FlixPatrol anti-bot protection (HTTP 403): url=%s",
                        url,
                    )
                    raise CrawlFetchError(
                        f"Blocked by FlixPatrol anti-bot challenge (HTTP 403) at {url}"
                    )

                logger.error(
                    "Non-retryable HTTP %d while fetching FlixPatrol: url=%s",
                    status_code,
                    url,
                )
                raise CrawlFetchError(f"FlixPatrol returned HTTP {status_code} for {url}")

        raise CrawlFetchError(f"Failed to fetch {url}") from last_error

    def crawl(self, target_date: date) -> list[RankingEntry]:
        """Fetch and parse Top 10 entries for the target date."""
        html = self.fetch_top10_html(target_date)
        return parse_top10_html(html, target_date)


def crawl_daily_rankings(
    target_date: date,
    settings: Settings,
    *,
    html_file: Path | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[RankingEntry]:
    """Crawl daily rankings from either a local HTML snapshot or FlixPatrol over HTTP."""
    if html_file is not None:
        logger.info("Loading FlixPatrol HTML snapshot from %s for %s", html_file, target_date)
        try:
            html = html_file.read_text(encoding="utf-8")
        except OSError as exc:
            logger.exception("Failed to read HTML snapshot file: %s", html_file)
            raise CrawlFetchError(f"Failed to read HTML snapshot file: {html_file}") from exc
        return parse_top10_html(html, target_date)

    crawler = FlixPatrolCrawler(
        url_template=settings.flixpatrol_url_template,
        timeout_seconds=settings.http_timeout_seconds,
        max_retries=settings.http_max_retries,
        transport=transport,
    )
    return crawler.crawl(target_date)
