"""Conversation persistence — SQLite-backed checkpoints for LangGraph.

Each thread (conversation) is checkpointed via a lightweight custom
SQLite store so the agent can resume long-running chats across restarts.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

_CHECKPOINT_DB_READY: bool = False


def _ensure_checkpoint_table() -> None:
    """Create the ``checkpoints`` table if it does not already exist.

    Called automatically on first access; safe to call multiple times.
    Uses ``CREATE TABLE IF NOT EXISTS`` so re-running in the same
    database is harmless.  The global flag is keyed by the current
    ``SQLITE_PATH`` to support temporary databases in tests.
    """
    global _CHECKPOINT_DB_READY
    current_path = settings.SQLITE_PATH

    # Reset the flag when the database path changes (e.g. test fixtures)
    if _CHECKPOINT_DB_READY and not hasattr(_ensure_checkpoint_table, "_db_path"):
        _CHECKPOINT_DB_READY = False
    if _CHECKPOINT_DB_READY and getattr(_ensure_checkpoint_table, "_db_path", "") == current_path:
        return

    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(current_path)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS checkpoints (
                thread_id   TEXT NOT NULL,
                checkpoint  TEXT NOT NULL,   -- JSON blob
                updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (thread_id)
            )
        """)
        conn.commit()
        _CHECKPOINT_DB_READY = True
        _ensure_checkpoint_table._db_path = current_path  # type: ignore[attr-defined]
        logger.info("Checkpoint table ready at %s", current_path)
    finally:
        conn.close()


def save_checkpoint(thread_id: str, state: dict[str, Any]) -> None:
    """Persist the serialisable portion of ``AgentState`` for a thread.

    Only lightweight keys are stored (messages list is skipped to keep
    the blob compact; LangGraph in-memory checkpoints already handle
    full state for the current process lifetime).
    """
    _ensure_checkpoint_table()

    # Strip LangChain message objects which aren't JSON-serialisable
    clean = {k: v for k, v in state.items() if k != "messages"}
    blob = json.dumps(clean, default=str, ensure_ascii=False)

    with sqlite3.connect(settings.SQLITE_PATH) as conn:
        conn.execute(
            """INSERT OR REPLACE INTO checkpoints (thread_id, checkpoint, updated_at)
               VALUES (?, ?, datetime('now'))""",
            (thread_id, blob),
        )
        conn.commit()

    logger.debug("Saved checkpoint for thread_id=%r (%d bytes)", thread_id, len(blob))


def load_checkpoint(thread_id: str) -> dict[str, Any] | None:
    """Return the last persisted lightweight checkpoint for *thread_id*.

    Returns None when no checkpoint exists for the given thread.
    """
    _ensure_checkpoint_table()

    with sqlite3.connect(settings.SQLITE_PATH) as conn:
        row = conn.execute(
            "SELECT checkpoint FROM checkpoints WHERE thread_id = ? ORDER BY updated_at DESC LIMIT 1",
            (thread_id,),
        ).fetchone()

    if row is None:
        return None

    blob = row[0] if isinstance(row, tuple) else row["checkpoint"]
    try:
        return json.loads(blob)
    except json.JSONDecodeError:
        logger.warning("Corrupt checkpoint for thread_id=%r", thread_id)
        return None


def delete_checkpoint(thread_id: str) -> bool:
    """Remove a checkpoint thread. Returns ``True`` if a row was deleted."""
    _ensure_checkpoint_table()

    with sqlite3.connect(settings.SQLITE_PATH) as conn:
        cur = conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,))
        conn.commit()
        return cur.rowcount > 0
