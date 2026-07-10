"""Structured logging configuration for InverTranca AI.

Configures the root logger with a readable text format suitable for
correlation with LangSmith traces and audit log ingestion.
"""

import logging
import sys

from .settings import settings

LOG_FORMAT = (
    "%(asctime)s | %(levelname)-8s | %(name)s:%(funcName)s:%(lineno)d | %(message)s"
)

DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


def setup_logging() -> None:
    """Configure the root logger.

    Sets up stdout logging with the configured level and format.
    Creates the storage directory if it does not yet exist.
    Silences noisy third-party loggers to keep output clean.
    """
    settings.STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))

    # Remove any existing handlers to avoid duplicates on reload
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(root.level)
    handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
    root.addHandler(handler)

    # Silence noisy third-party loggers at lower levels
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("chromadb").setLevel(logging.WARNING)
    logging.getLogger("yfinance").setLevel(logging.WARNING)

    root.info("Logging configured at level %s", settings.LOG_LEVEL)
