"""CLI entrypoint for netflix_bot."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from netflix_bot.config import Settings
from netflix_bot.crawler.models import RankingEntry
from netflix_bot.crawler.tudum import crawl_tudum_rankings
from netflix_bot.db.connection import create_connection, init_schema
from netflix_bot.db.repository import NetflixRepository
from netflix_bot.exceptions import NetflixBotError
from netflix_bot.logging_config import setup_logging

logger = logging.getLogger(__name__)

_CATEGORY_LABELS: dict[str, str] = {
    "tv_shows": "TV 쇼 (TV)",
    "movies": "영화 (Films)",
    "overall": "전체 (Overall)",
}


def _parse_iso_date(value: str) -> date:
    """Parse YYYY-MM-DD CLI date option."""
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid date '{value}'. Expected YYYY-MM-DD format."
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="netflix-bot",
        description="Netflix South Korea Top 10 (Tudum) crawler and DuckDB store CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    crawl_parser = subparsers.add_parser(
        "crawl",
        help="Fetch official Netflix Tudum South Korea Top 10 TSV and upsert into DuckDB",
    )
    crawl_parser.add_argument(
        "--date",
        type=_parse_iso_date,
        default=None,
        help="Target date in YYYY-MM-DD (selects latest Tudum week <= date; default: latest week)",
    )
    crawl_parser.add_argument(
        "--tsv-file",
        type=Path,
        default=None,
        help="Optional local Tudum TSV file to parse instead of downloading live data",
    )
    crawl_parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Optional override for DuckDB file path",
    )

    show_parser = subparsers.add_parser(
        "show",
        help="Display stored Netflix South Korea Top 10 rankings from DuckDB",
    )
    show_parser.add_argument(
        "--date",
        type=_parse_iso_date,
        default=None,
        help="Specific ranking week (YYYY-MM-DD); defaults to latest stored week",
    )
    show_parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Optional override for DuckDB file path",
    )

    return parser


def format_rankings_report(rank_date: date, grouped: dict[str, list[RankingEntry]]) -> str:
    """Format grouped Top 10 rankings as a readable Korean text report."""
    lines: list[str] = [f"넷플릭스 대한민국 Top 10 (기준 주차: {rank_date.isoformat()})"]
    ordered_categories = ["tv_shows", "movies", "overall"]
    remaining = [cat for cat in sorted(grouped.keys()) if cat not in ordered_categories]

    for category in [*ordered_categories, *remaining]:
        items = grouped.get(category)
        if not items:
            continue
        label = _CATEGORY_LABELS.get(category, category)
        lines.append("")
        lines.append(f"[{label}]")
        for item in items:
            weeks_suffix = (
                f" (누적 {item.cumulative_weeks}주)"
                if item.cumulative_weeks is not None
                else ""
            )
            lines.append(f"  {item.rank:2d}. {item.title}{weeks_suffix}")

    return "\n".join(lines) + "\n"


def run_crawl(
    settings: Settings,
    *,
    target_date: date | None = None,
    tsv_file: Path | None = None,
    db_path: Path | None = None,
) -> int:
    """Execute the crawl command and persist rankings to DuckDB."""
    resolved_db_path = db_path or settings.duckdb_path

    logger.info(
        "Running crawl command (source=tudum): target_date=%s, db_path=%s",
        target_date or "latest",
        resolved_db_path,
    )
    entries = crawl_tudum_rankings(
        settings,
        target_date=target_date,
        tsv_file=tsv_file,
    )

    conn = create_connection(resolved_db_path)
    try:
        init_schema(conn)
        repo = NetflixRepository(conn)
        summary = repo.save_daily_snapshot(entries)
    finally:
        conn.close()

    logger.info(
        "Crawl completed successfully for week=%s (contents=%d, rankings=%d, categories=%s)",
        summary.rank_date,
        summary.contents_upserted,
        summary.rankings_upserted,
        summary.counts_by_category,
    )
    return 0


def run_show(
    settings: Settings,
    *,
    target_date: date | None = None,
    db_path: Path | None = None,
) -> int:
    """Query DuckDB and write formatted Top 10 rankings to stdout."""
    resolved_db_path = db_path or settings.duckdb_path
    conn = create_connection(resolved_db_path)
    try:
        init_schema(conn)
        repo = NetflixRepository(conn)
        resolved_date = target_date or repo.get_latest_rank_date()
        if resolved_date is None:
            logger.warning("No rankings stored in DuckDB at %s", resolved_db_path)
            return 1
        grouped = repo.get_rankings_by_date(resolved_date)
    finally:
        conn.close()

    if not grouped:
        logger.warning("No rankings found in DuckDB for week=%s", resolved_date)
        return 1

    sys.stdout.write(format_rankings_report(resolved_date, grouped))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI main function returning an OS exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = Settings()
    setup_logging(log_level=settings.log_level, log_file=settings.log_file or None)

    try:
        if args.command == "crawl":
            return run_crawl(
                settings,
                target_date=args.date,
                tsv_file=args.tsv_file,
                db_path=args.db_path,
            )
        if args.command == "show":
            return run_show(
                settings,
                target_date=args.date,
                db_path=args.db_path,
            )
        parser.error(f"Unsupported command: {args.command}")
    except NetflixBotError as exc:
        logger.error("Command '%s' failed: %s", args.command, exc)
        return 1
    except Exception:
        logger.exception("Unexpected error while executing command '%s'", args.command)
        return 1


if __name__ == "__main__":
    sys.exit(main())
