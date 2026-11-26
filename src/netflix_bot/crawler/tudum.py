"""Netflix official Tudum Top 10 TSV fetcher and parser."""

from __future__ import annotations

import csv
import logging
import re
import time
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from netflix_bot.crawler.models import RankingEntry, utc_now_naive
from netflix_bot.exceptions import CrawlFetchError, CrawlParseError

if TYPE_CHECKING:
    from netflix_bot.config import Settings

logger = logging.getLogger(__name__)

DEFAULT_TUDUM_TSV_URL = "https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv"
DEFAULT_COUNTRY_ISO2 = "KR"
DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": "netflix-bot/0.1.0 (+https://github.com/skoh5/python-bot)",
    "Accept": "text/tab-separated-values,text/plain,*/*",
}

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_SLUG_CLEAN_PATTERN = re.compile(r"[^a-z0-9]+")
_REQUIRED_COLUMNS = {
    "country_iso2",
    "week",
    "category",
    "weekly_rank",
    "show_title",
    "season_title",
    "cumulative_weeks_in_top_10",
}
_CATEGORY_MAP: dict[str, str] = {
    "films": "movies",
    "tv": "tv_shows",
}


def build_tudum_content_id(title: str, category: str) -> str:
    """Create a deterministic content_id slug from category and title."""
    normalized = _SLUG_CLEAN_PATTERN.sub("-", title.strip().lower()).strip("-")
    if not normalized:
        normalized = "unknown"
    return f"{category}:{normalized}"


def _normalize_category(raw_category: str) -> str | None:
    """Map Tudum category labels ('Films', 'TV') to canonical names."""
    return _CATEGORY_MAP.get(raw_category.strip().lower())


def _resolve_display_title(show_title: str, season_title: str) -> str:
    """Prefer season_title for TV shows when present and not 'N/A'."""
    clean_season = season_title.strip()
    if clean_season and clean_season.upper() != "N/A":
        return clean_season
    return show_title.strip()


def _parse_optional_int(raw_value: str, field_name: str) -> int | None:
    """Parse an optional positive integer field from TSV."""
    cleaned = raw_value.strip()
    if not cleaned or cleaned.upper() == "N/A":
        return None
    try:
        return int(cleaned)
    except ValueError:
        logger.warning("Invalid integer for %s: %r", field_name, raw_value)
        return None


def parse_tudum_tsv_lines(
    lines: Iterable[str],
    *,
    country_iso2: str = DEFAULT_COUNTRY_ISO2,
    target_date: date | None = None,
    crawled_at: datetime | None = None,
) -> list[RankingEntry]:
    """Parse Netflix Tudum country TSV lines into RankingEntry objects for one week.

    If target_date is omitted, selects the latest week available for the country.
    If target_date is provided, selects the latest available week <= target_date.
    """
    target_country = country_iso2.strip().upper()
    reader = csv.DictReader(lines, delimiter="\t")

    if not reader.fieldnames:
        logger.error("Tudum TSV has no header row")
        raise CrawlParseError("Tudum TSV is empty or missing header row")

    header_set = {name.strip() for name in reader.fieldnames if name}
    missing = _REQUIRED_COLUMNS - header_set
    if missing:
        logger.error("Tudum TSV missing required columns: %s", sorted(missing))
        raise CrawlParseError(f"Tudum TSV missing required columns: {sorted(missing)}")

    rows_by_week: dict[date, list[dict[str, str]]] = defaultdict(list)
    for row in reader:
        if (row.get("country_iso2") or "").strip().upper() != target_country:
            continue

        week_raw = (row.get("week") or "").strip()
        try:
            week_date = date.fromisoformat(week_raw)
        except ValueError:
            logger.warning("Skipping row with invalid week date: %r", week_raw)
            continue

        if target_date is not None and week_date > target_date:
            continue

        rows_by_week[week_date].append(row)

    if not rows_by_week:
        logger.error(
            "No Tudum Top 10 rows found for country=%s, target_date=%s",
            target_country,
            target_date,
        )
        raise CrawlParseError(
            f"No Tudum Top 10 data found for country={target_country}, target_date={target_date}"
        )

    selected_week = max(rows_by_week.keys())
    selected_rows = rows_by_week[selected_week]
    timestamp = crawled_at or utc_now_naive()

    entries: list[RankingEntry] = []
    counts_by_category: dict[str, int] = defaultdict(int)

    for row in selected_rows:
        category = _normalize_category(row.get("category") or "")
        if category is None:
            logger.warning("Skipping unknown Tudum category: %r", row.get("category"))
            continue

        rank_raw = (row.get("weekly_rank") or "").strip()
        try:
            rank = int(rank_raw)
        except ValueError:
            logger.warning("Skipping row with non-integer weekly_rank: %r", rank_raw)
            continue

        if not 1 <= rank <= 10:
            logger.warning("Skipping out-of-range weekly_rank=%d in category=%s", rank, category)
            continue

        title = _resolve_display_title(
            row.get("show_title") or "",
            row.get("season_title") or "",
        )
        if not title:
            logger.warning("Skipping row with empty title at rank=%d (%s)", rank, category)
            continue

        cumulative_weeks = _parse_optional_int(
            row.get("cumulative_weeks_in_top_10") or "",
            "cumulative_weeks_in_top_10",
        )
        content_id = build_tudum_content_id(title, category)

        entries.append(
            RankingEntry(
                rank_date=selected_week,
                category=category,
                rank=rank,
                content_id=content_id,
                title=title,
                flixpatrol_url=None,
                points=None,
                cumulative_weeks=cumulative_weeks,
                crawled_at=timestamp,
            )
        )
        counts_by_category[category] += 1

    if not entries:
        logger.error(
            "Parsed 0 valid ranking entries from Tudum TSV for week=%s, country=%s",
            selected_week,
            target_country,
        )
        raise CrawlParseError(
            f"Parsed 0 valid ranking entries for week={selected_week}, country={target_country}"
        )

    entries.sort(key=lambda item: (item.category, item.rank))
    logger.info(
        "Parsed Netflix Tudum Top 10: country=%s, week=%s, total=%d, categories=%s",
        target_country,
        selected_week,
        len(entries),
        dict(counts_by_category),
    )
    return entries


class TudumCrawler:
    """Streaming HTTP client for the official Netflix Tudum Top 10 country TSV."""

    def __init__(
        self,
        *,
        tsv_url: str = DEFAULT_TUDUM_TSV_URL,
        country_iso2: str = DEFAULT_COUNTRY_ISO2,
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        backoff_base_seconds: float = 1.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._tsv_url = tsv_url
        self._country_iso2 = country_iso2
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds))
        self._max_retries = max_retries
        self._backoff_base_seconds = backoff_base_seconds
        self._transport = transport

    def crawl(self, target_date: date | None = None) -> list[RankingEntry]:
        """Stream and parse Netflix Tudum Top 10 entries with retry and backoff."""
        logger.info(
            "Fetching Netflix Tudum Top 10 TSV: country=%s, target_date=%s, url=%s",
            self._country_iso2,
            target_date or "latest",
            self._tsv_url,
        )
        last_error: Exception | None = None

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self._timeout,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            for attempt in range(1, self._max_retries + 1):
                try:
                    with client.stream("GET", self._tsv_url) as response:
                        status_code = response.status_code
                        if status_code == 200:
                            logger.info(
                                "Connected to Tudum TSV stream (status=%d), parsing country=%s",
                                status_code,
                                self._country_iso2,
                            )
                            return parse_tudum_tsv_lines(
                                response.iter_lines(),
                                country_iso2=self._country_iso2,
                                target_date=target_date,
                            )

                        if status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                            wait_seconds = self._backoff_base_seconds * (2 ** (attempt - 1))
                            logger.warning(
                                "Retryable HTTP %d on attempt %d/%d for %s (retrying in %.1fs)",
                                status_code,
                                attempt,
                                self._max_retries,
                                self._tsv_url,
                                wait_seconds,
                            )
                            time.sleep(wait_seconds)
                            continue

                        logger.error(
                            "Non-retryable HTTP %d while fetching Tudum TSV: url=%s",
                            status_code,
                            self._tsv_url,
                        )
                        raise CrawlFetchError(
                            f"Netflix Tudum returned HTTP {status_code} for {self._tsv_url}"
                        )
                except httpx.HTTPError as exc:
                    last_error = exc
                    if attempt < self._max_retries:
                        wait_seconds = self._backoff_base_seconds * (2 ** (attempt - 1))
                        logger.warning(
                            "HTTP error on attempt %d/%d for %s: %s (retrying in %.1fs)",
                            attempt,
                            self._max_retries,
                            self._tsv_url,
                            exc,
                            wait_seconds,
                        )
                        time.sleep(wait_seconds)
                        continue
                    logger.exception(
                        "Failed to fetch Tudum TSV after %d attempts: url=%s",
                        self._max_retries,
                        self._tsv_url,
                    )
                    raise CrawlFetchError(
                        f"Failed to fetch {self._tsv_url} after {self._max_retries} attempts"
                    ) from exc

        raise CrawlFetchError(f"Failed to fetch {self._tsv_url}") from last_error


def crawl_tudum_rankings(
    settings: Settings,
    *,
    target_date: date | None = None,
    tsv_file: Path | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[RankingEntry]:
    """Load Netflix Tudum Top 10 rankings from a local TSV file or official live URL."""
    if tsv_file is not None:
        logger.info(
            "Loading local Tudum TSV file: path=%s, country=%s, target_date=%s",
            tsv_file,
            settings.tudum_country_iso2,
            target_date or "latest",
        )
        try:
            with tsv_file.open("r", encoding="utf-8", newline="") as handle:
                return parse_tudum_tsv_lines(
                    handle,
                    country_iso2=settings.tudum_country_iso2,
                    target_date=target_date,
                )
        except OSError as exc:
            logger.exception("Failed to read Tudum TSV file: %s", tsv_file)
            raise CrawlFetchError(f"Failed to read Tudum TSV file: {tsv_file}") from exc

    crawler = TudumCrawler(
        tsv_url=settings.tudum_tsv_url,
        country_iso2=settings.tudum_country_iso2,
        timeout_seconds=settings.http_timeout_seconds,
        max_retries=settings.http_max_retries,
        transport=transport,
    )
    return crawler.crawl(target_date=target_date)
