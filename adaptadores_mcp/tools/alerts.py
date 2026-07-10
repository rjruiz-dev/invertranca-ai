"""Alert tool — create price alerts stored in SQLite."""

from __future__ import annotations

import datetime as dt
import logging

from adaptadores_mcp.security import sanitise_ticker, validate_user_id

logger = logging.getLogger(__name__)


def create_alert(ticker: str, condition: str, target_price: float, user_id: str) -> dict:
    """Create a price alert for *ticker*.

    Args:
        ticker: U.S. underlying symbol.
        condition: '>' or '<'.
        target_price: trigger threshold.
        user_id: demo RBAC.
    """
    try:
        ticker = sanitise_ticker(ticker)
        validate_user_id(user_id)
        if condition not in (">", "<"):
            raise ValueError("condition must be '>' or '<'")
        if target_price <= 0:
            raise ValueError("target_price must be positive")
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with get_connection() as conn:
            cursor = conn.execute(
                """INSERT INTO alerts (user_id, ticker, condition, target, status, created_at)
                   VALUES (?, ?, ?, ?, 'active', ?)""",
                (user_id, ticker, condition, target_price, now),
            )
            conn.commit()
            alert_id = cursor.lastrowid

        return {
            "ok": True,
            "data": {"alert_id": alert_id, "ticker": ticker, "condition": condition, "target_price": target_price, "status": "active", "created_at": now},
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("create_alert failed for %s", ticker)
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}
