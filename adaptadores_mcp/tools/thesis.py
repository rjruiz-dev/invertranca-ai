"""Thesis tool — create, close, and list investment theses."""

from __future__ import annotations

import datetime as dt
import logging

from adaptadores_mcp.security import sanitise_ticker, validate_user_id

logger = logging.getLogger(__name__)

VALID_PREDICTIONS = {"bullish", "bearish", "neutral"}


def create_thesis(
    ticker: str,
    prediction: str,
    target_price: float,
    rationale: str,
    user_id: str,
) -> dict:
    """Persist an investment thesis with status 'open'."""
    try:
        ticker = sanitise_ticker(ticker)
        validate_user_id(user_id)
        if prediction not in VALID_PREDICTIONS:
            raise ValueError(f"prediction must be one of {sorted(VALID_PREDICTIONS)}")
        if target_price <= 0:
            raise ValueError("target_price must be positive")
        rationale = (rationale or "")[:2000]
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with get_connection() as conn:
            cursor = conn.execute(
                """INSERT INTO theses (user_id, ticker, prediction, target_price, rationale, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'open', ?)""",
                (user_id, ticker, prediction, target_price, rationale, now),
            )
            conn.commit()
            thesis_id = cursor.lastrowid

        return {
            "ok": True,
            "data": {
                "thesis_id": thesis_id,
                "ticker": ticker,
                "prediction": prediction,
                "target_price": target_price,
                "status": "open",
                "created_at": now,
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("create_thesis failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}


def close_thesis(thesis_id: int, actual_price: float, user_id: str) -> dict:
    """Close an open thesis and record the outcome."""
    try:
        validate_user_id(user_id)
        if thesis_id <= 0:
            raise ValueError("thesis_id must be positive")
        if actual_price <= 0:
            raise ValueError("actual_price must be positive")
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with get_connection() as conn:
            row = conn.execute(
                "SELECT id, ticker, target_price, prediction FROM theses WHERE id = ? AND status = 'open'",
                (thesis_id,),
            ).fetchone()
            if row is None:
                return {"ok": False, "data": None, "error": f"thesis {thesis_id} not found or already closed", "meta": {}}

            conn.execute(
                "UPDATE theses SET status = 'closed', closed_at = ?, actual_price = ? WHERE id = ?",
                (now, actual_price, thesis_id),
            )
            conn.commit()

        target = float(row["target_price"])
        diff = actual_price - target
        diff_pct = round(diff / target * 100, 2) if target else None
        correct = (row["prediction"] == "bullish" and diff > 0) or (row["prediction"] == "bearish" and diff < 0) or (row["prediction"] == "neutral")

        return {
            "ok": True,
            "data": {
                "thesis_id": thesis_id,
                "ticker": row["ticker"],
                "target_price": target,
                "actual_price": actual_price,
                "difference": round(diff, 2),
                "difference_pct": diff_pct,
                "prediction_correct": correct,
                "closed_at": now,
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("close_thesis failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}


def list_theses(user_id: str, status: str | None = None) -> dict:
    """List theses for *user_id*, optionally filtered by status."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM theses WHERE user_id = ? AND status = ? ORDER BY created_at DESC",
                    (user_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM theses WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
                ).fetchall()

        theses = [
            {
                "id": r["id"],
                "ticker": r["ticker"],
                "prediction": r["prediction"],
                "target_price": float(r["target_price"]) if r["target_price"] else None,
                "rationale": r["rationale"],
                "status": r["status"],
                "created_at": r["created_at"],
                "closed_at": r["closed_at"],
                "actual_price": float(r["actual_price"]) if r["actual_price"] else None,
            }
            for r in rows
        ]

        return {"ok": True, "data": {"theses": theses, "count": len(theses)}, "error": None, "meta": {}}
    except Exception as exc:
        logger.exception("list_theses failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}
