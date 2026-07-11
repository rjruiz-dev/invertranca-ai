"""Local audit log with JSON Lines daily rotation.

Every LangGraph invocation produces one audit record written to a daily
file at ``data/audit/invertranca-ai-{YYYY-MM-DD}.jsonl``.  Rotation is
date-based: a new file starts at midnight.  Files older than 30 days are
deleted on the next write.

The primary entry point is ``log_audit_event()``, designed to be called
from agent nodes and the API layer.

Records follow this schema::

    {
        "timestamp": "2026-07-10T14:30:00Z",
        "thread_id": "...",
        "intent": "educativa",
        "nodes_visited": ["router", "retrieve", "generate", "evidence_gate", "respond"],
        "tools_called": ["get_quote"],
        "input_summary": "¿Qué es una caución?",
        "output_summary": "Una caución es...",
        "evidence_status": "passed",
        "error_if_any": null
    }
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

# ── module-level lock for thread-safe writes ────────────────────────────────

_lock = threading.Lock()

# ── public API ──────────────────────────────────────────────────────────────


def log_audit_event(
    thread_id: str = "",
    intent: str | None = None,
    nodes_visited: list[str] | None = None,
    tools_called: list[str] | None = None,
    input_summary: str = "",
    output_summary: str = "",
    evidence_status: str = "",
    error_if_any: str | None = None,
    run_id: str = "",
) -> None:
    """Append an audit record to today's JSON Lines file.

    All parameters are optional; an empty string or ``None`` is written
    as a JSON ``null`` where appropriate.

    This function is safe to call from multiple threads — writes are
    serialised with a module-level lock.

    Args:
        thread_id: Conversation thread identifier.
        intent: Detected intent label.
        nodes_visited: Ordered list of graph node names visited.
        tools_called: Names of MCP tools invoked.
        input_summary: First 200 chars of the user message.
        output_summary: First 200 chars of the final answer.
        evidence_status: ``"passed"``, ``"failed"``, or ``"not_applicable"``.
        error_if_any: Error message if the run failed.
        run_id: Internal agent ``run_id`` for correlation.
    """
    try:
        _ensure_audit_dir()
        _rotate_if_needed()
        record = _build_record(
            thread_id=thread_id,
            intent=intent,
            nodes_visited=nodes_visited,
            tools_called=tools_called,
            input_summary=input_summary,
            output_summary=output_summary,
            evidence_status=evidence_status,
            error_if_any=error_if_any,
            run_id=run_id,
        )
        _write_line(record)
        logger.debug("audit → %s intent=%s thread=%s", record["evidence_status"], intent, thread_id)
    except Exception as exc:
        logger.warning("Failed to write audit event: %s", exc)


def cleanup_old_audit_files(retention_days: int = 30) -> int:
    """Delete audit files older than *retention_days*.

    Only removes files matching the pattern ``invertranca-ai-*.jsonl``
    inside the audit directory.

    Args:
        retention_days: Files older than this many days are deleted.

    Returns:
        Number of files removed.
    """
    audit_dir = _audit_dir()
    if not audit_dir.exists():
        return 0

    cutoff = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=retention_days)
    removed = 0

    for fpath in audit_dir.glob("invertranca-ai-*.jsonl"):
        try:
            parts = fpath.stem.split("-", 2)  # invertranca-ai-YYYY-MM-DD
            if len(parts) >= 3:
                file_date = dt.date.fromisoformat(parts[2])
                if file_date < cutoff:
                    fpath.unlink()
                    removed += 1
                    logger.info("audit cleanup → removed %s", fpath.name)
        except (ValueError, OSError) as exc:
            logger.debug("audit cleanup → skip %s: %s", fpath.name, exc)

    return removed


# ── helpers ─────────────────────────────────────────────────────────────────


def _audit_dir() -> Path:
    return settings.DATA_DIR / "audit"


def _today_file() -> Path:
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    return _audit_dir() / f"invertranca-ai-{today}.jsonl"


def _ensure_audit_dir() -> None:
    _audit_dir().mkdir(parents=True, exist_ok=True)


def _rotate_if_needed() -> None:
    """Rotate (create today's file if missing) and clean up old files."""
    fpath = _today_file()
    if not fpath.exists():
        fpath.touch(exist_ok=True)
        logger.info("audit → new daily file %s", fpath.name)

    # Always attempt cleanup — cheap no-op when nothing is old enough.
    try:
        cleanup_old_audit_files(retention_days=30)
    except Exception:
        pass


def _build_record(
    thread_id: str,
    intent: str | None,
    nodes_visited: list[str] | None,
    tools_called: list[str] | None,
    input_summary: str,
    output_summary: str,
    evidence_status: str,
    error_if_any: str | None,
    run_id: str,
) -> dict[str, Any]:
    return {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "thread_id": thread_id,
        "intent": intent,
        "nodes_visited": nodes_visited or [],
        "tools_called": tools_called or [],
        "input_summary": _truncate(input_summary, 200),
        "output_summary": _truncate(output_summary, 200),
        "evidence_status": evidence_status,
        "error_if_any": error_if_any,
        "run_id": run_id,
    }


def _write_line(record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
    with _lock:
        with open(_today_file(), "a", encoding="utf-8") as fh:
            fh.write(line)


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."
