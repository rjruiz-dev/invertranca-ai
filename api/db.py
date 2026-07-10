"""SQLite database initialization and connection management."""

import logging
import sqlite3

from config.settings import settings

logger = logging.getLogger(__name__)

SCHEMA_PATH = settings.DATA_DIR / "schema.sql"


def get_connection() -> sqlite3.Connection:
    """Return a new SQLite connection with WAL mode and foreign keys enabled.

    Each call creates an independent connection.  Callers are responsible
    for closing it (or using it as a context manager).
    """
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create tables from schema.sql if they do not already exist.

    Safe to call multiple times — every CREATE uses IF NOT EXISTS.
    """
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not SCHEMA_PATH.exists():
        logger.warning("Schema file not found at %s — skipping db init", SCHEMA_PATH)
        return

    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection() as conn:
        conn.executescript(schema)
        conn.commit()
    logger.info("Database initialized from %s", SCHEMA_PATH)
