"""DuckDB connection management and schema initialization."""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from netflix_bot.exceptions import RepositoryError

logger = logging.getLogger(__name__)

SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS contents (
        content_id VARCHAR PRIMARY KEY,
        title VARCHAR NOT NULL,
        category VARCHAR NOT NULL,
        flixpatrol_url VARCHAR,
        genres VARCHAR,
        created_at TIMESTAMP NOT NULL,
        updated_at TIMESTAMP NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS daily_rankings (
        rank_date DATE NOT NULL,
        category VARCHAR NOT NULL,
        rank INTEGER NOT NULL,
        content_id VARCHAR NOT NULL,
        title VARCHAR NOT NULL,
        points INTEGER,
        cumulative_weeks INTEGER,
        crawled_at TIMESTAMP NOT NULL,
        PRIMARY KEY (rank_date, category, rank)
    )
    """,
    """
    ALTER TABLE daily_rankings
    ADD COLUMN IF NOT EXISTS cumulative_weeks INTEGER
    """,
    """
    CREATE TABLE IF NOT EXISTS user_preferences (
        user_id VARCHAR NOT NULL,
        content_id VARCHAR NOT NULL,
        preference VARCHAR NOT NULL,
        score DOUBLE NOT NULL,
        source_date DATE,
        updated_at TIMESTAMP NOT NULL,
        PRIMARY KEY (user_id, content_id)
    )
    """,
)


def create_connection(db_path: str | Path) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection, creating parent directories for file-backed DBs."""
    db_target = str(db_path)
    try:
        if db_target != ":memory:":
            Path(db_target).parent.mkdir(parents=True, exist_ok=True)
        conn = duckdb.connect(database=db_target)
        logger.info("Connected to DuckDB: %s", db_target)
        return conn
    except Exception as exc:
        logger.exception("Failed to connect to DuckDB at %s", db_target)
        raise RepositoryError(f"Failed to connect to DuckDB at {db_target}") from exc


def init_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Initialize required DuckDB tables if they do not already exist."""
    try:
        for statement in SCHEMA_STATEMENTS:
            conn.execute(statement)
        logger.info("Initialized DuckDB schema (contents, daily_rankings, user_preferences)")
    except Exception as exc:
        logger.exception("Failed to initialize DuckDB schema")
        raise RepositoryError("Failed to initialize DuckDB schema") from exc
