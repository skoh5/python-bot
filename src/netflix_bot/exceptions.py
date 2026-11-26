"""Domain exception hierarchy for netflix_bot."""


class NetflixBotError(Exception):
    """Base exception for all netflix_bot errors."""


class ConfigError(NetflixBotError):
    """Raised when configuration values are invalid or missing."""


class CrawlError(NetflixBotError):
    """Base exception for FlixPatrol crawling errors."""


class CrawlFetchError(CrawlError):
    """Raised when fetching FlixPatrol HTML fails."""


class CrawlParseError(CrawlError):
    """Raised when parsing FlixPatrol HTML fails or yields no rankings."""


class RepositoryError(NetflixBotError):
    """Raised when a DuckDB operation fails."""


class SlackDeliveryError(NetflixBotError):
    """Raised when delivering a Slack message fails."""
