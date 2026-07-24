"""Alert tools — create and evaluate price alerts stored in SQLite."""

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


def evaluate_alerts(user_id: str) -> dict:
    """Evaluate all active alerts for *user_id* against current cached prices.

    Reads active alerts from SQLite, fetches the latest quote for each
    ticker (cache-first, yfinance fallback), and marks triggered alerts.
    Returns a summary with triggered and still-active alerts.

    Args:
        user_id: demo RBAC.
    """
    try:
        validate_user_id(user_id)
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection
    from adaptadores_mcp.tools.quotes import get_quote

    try:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT id, ticker, condition, target FROM alerts WHERE user_id = ? AND status = 'active'",
                (user_id,),
            ).fetchall()

        if not rows:
            return {
                "ok": True,
                "data": {"evaluated": 0, "triggered": [], "active": [], "message": "No hay alertas activas."},
                "error": None,
                "meta": {},
            }

        triggered: list[dict] = []
        active: list[dict] = []
        now = dt.datetime.now(dt.timezone.utc).isoformat()

        for row in rows:
            alert_id = row["id"]
            ticker = row["ticker"]
            condition = row["condition"]
            target = float(row["target"])

            quote_result = get_quote(ticker, user_id)
            if not quote_result["ok"]:
                # Could not get price — keep alert active, note the error
                active.append({
                    "alert_id": alert_id,
                    "ticker": ticker,
                    "condition": condition,
                    "target": target,
                    "status": "active",
                    "note": f"No se pudo obtener el precio: {quote_result['error']}",
                })
                continue

            price = quote_result["data"]["price"]
            is_triggered = (condition == ">" and price > target) or (condition == "<" and price < target)

            if is_triggered:
                with get_connection() as conn:
                    conn.execute(
                        "UPDATE alerts SET status = 'triggered', triggered_at = ? WHERE id = ?",
                        (now, alert_id),
                    )
                    conn.commit()
                triggered.append({
                    "alert_id": alert_id,
                    "ticker": ticker,
                    "condition": condition,
                    "target": target,
                    "current_price": price,
                    "status": "triggered",
                })
            else:
                active.append({
                    "alert_id": alert_id,
                    "ticker": ticker,
                    "condition": condition,
                    "target": target,
                    "current_price": price,
                    "status": "active",
                })

        return {
            "ok": True,
            "data": {
                "evaluated": len(rows),
                "triggered": triggered,
                "active": active,
                "message": (
                    f"{len(triggered)} alerta(s) disparada(s), "
                    f"{len(active)} aún activa(s)."
                ),
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("evaluate_alerts failed for %s", user_id)
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}
