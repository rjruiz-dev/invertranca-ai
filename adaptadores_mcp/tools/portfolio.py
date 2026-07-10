"""Portfolio tools — raw positions, allocation, concentration analysis."""

from __future__ import annotations

import logging
from collections import defaultdict

from adaptadores_mcp.security import validate_user_id

logger = logging.getLogger(__name__)


def get_portfolio(user_id: str) -> dict:
    """Return the raw portfolio positions from the operaciones table."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT o.id, o.ticker, o.cantidad, o.precio, o.monto, o.moneda,
                          o.fecha_liquidacion, b.name AS broker_name
                   FROM operaciones o
                   LEFT JOIN brokers b ON o.broker_id = b.id
                   ORDER BY o.fecha_liquidacion DESC"""
            ).fetchall()

        positions = [
            {
                "id": r["id"],
                "ticker": r["ticker"],
                "cantidad": float(r["cantidad"]) if r["cantidad"] is not None else 0.0,
                "precio": float(r["precio"]) if r["precio"] is not None else 0.0,
                "monto": float(r["monto"]) if r["monto"] is not None else 0.0,
                "moneda": r["moneda"],
                "fecha_liquidacion": r["fecha_liquidacion"],
                "broker": r["broker_name"],
            }
            for r in rows
        ]

        return {
            "ok": True,
            "data": {"positions": positions, "count": len(positions)},
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("get_portfolio failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}


def calculate_portfolio_allocation(user_id: str) -> dict:
    """Return percentage allocation by ticker and by asset class."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT o.ticker, o.monto, o.moneda, i.asset_class
                   FROM operaciones o
                   LEFT JOIN instrumentos i ON o.ticker = i.ticker"""
            ).fetchall()

        if not rows:
            return {
                "ok": True,
                "data": {"by_ticker": {}, "by_asset_class": {}, "by_currency": {}, "total": 0.0},
                "error": None,
                "meta": {"empty": True},
            }

        total = sum(abs(float(r["monto"])) for r in rows if r["monto"] is not None)
        if total == 0:
            return {
                "ok": True,
                "data": {"by_ticker": {}, "by_asset_class": {}, "by_currency": {}, "total": 0.0},
                "error": None,
                "meta": {},
            }

        by_ticker: dict[str, float] = defaultdict(float)
        by_asset: dict[str, float] = defaultdict(float)
        by_currency: dict[str, float] = defaultdict(float)

        for r in rows:
            monto = float(r["monto"]) if r["monto"] is not None else 0.0
            ticker = r["ticker"] or "sin_ticker"
            asset_class = r["asset_class"] or "unknown"
            currency = r["moneda"] or "USD"

            by_ticker[ticker] += abs(monto)
            by_asset[asset_class] += abs(monto)
            by_currency[currency] += abs(monto)

        return {
            "ok": True,
            "data": {
                "by_ticker": {k: round(v / total * 100, 2) for k, v in by_ticker.items()},
                "by_asset_class": {k: round(v / total * 100, 2) for k, v in by_asset.items()},
                "by_currency": {k: round(v / total * 100, 2) for k, v in by_currency.items()},
                "total": round(total, 2),
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("calculate_portfolio_allocation failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}


def analyze_concentration(user_id: str, threshold: float = 0.20) -> dict:
    """Return top-5 concentration positions and flag any exceeding *threshold*."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT ticker, SUM(ABS(monto)) as total_monto
                   FROM operaciones
                   WHERE monto IS NOT NULL
                   GROUP BY ticker
                   ORDER BY total_monto DESC"""
            ).fetchall()

        if not rows:
            return {
                "ok": True,
                "data": {"top_5": [], "flags": [], "concentration_warning": False},
                "error": None,
                "meta": {},
            }

        grand_total = sum(float(r["total_monto"]) for r in rows)
        top_5 = [
            {
                "ticker": r["ticker"],
                "monto": round(float(r["total_monto"]), 2),
                "pct": round(float(r["total_monto"]) / grand_total * 100, 2),
            }
            for r in rows[:5]
        ]

        flags = [
            f"{item['ticker']}: {item['pct']}%"
            for item in top_5
            if item["pct"] / 100 > threshold
        ]
        concentration_warning = len(flags) > 0

        return {
            "ok": True,
            "data": {
                "top_5": top_5,
                "flags": flags,
                "concentration_warning": concentration_warning,
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("analyze_concentration failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}
