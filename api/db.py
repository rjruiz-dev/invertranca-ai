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
    Also applies lightweight additive migrations (e.g., new columns) so
    existing databases keep working after schema changes.
    """
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not SCHEMA_PATH.exists():
        logger.warning("Schema file not found at %s — skipping db init", SCHEMA_PATH)
        return

    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection() as conn:
        conn.executescript(schema)
        # Lightweight migration: ensure the user_id column exists on the
        # operaciones table for deployments created before the idempotent-upload
        # change. Adding a nullable TEXT column is backward-compatible.
        _ensure_column(conn, "operaciones", "user_id", "TEXT")
        # Seed a default broker so portfolio uploads can reference broker_id=1.
        conn.execute(
            "INSERT OR IGNORE INTO brokers (id, name) VALUES (?, ?)",
            (1, "Bullmarket"),
        )
        conn.commit()
    logger.info("Database initialized from %s", SCHEMA_PATH)


def _ensure_column(conn, table: str, column: str, ddl_type: str) -> None:
    """Add *column* to *table* if it does not already exist.

    SQLite pre-3.16.0 does not support ``ALTER TABLE ... ADD COLUMN IF NOT
    EXISTS``, so we inspect ``PRAGMA table_info`` and run the ALTER only when
    the column is absent. This is intentionally limited to additive migrations.
    """
    existing = {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table})")
    }
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}")
        logger.info("Applied migration: added %s.%s (%s)", table, column, ddl_type)
