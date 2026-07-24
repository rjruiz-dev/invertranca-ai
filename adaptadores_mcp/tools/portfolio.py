"""Herramientas de portfolio — posiciones brutas, asignación y análisis de concentración.

Las tools de este módulo interpretan la tabla ``operaciones`` como un libro
histórico (Bullmarket "Cuenta Corriente") y derivan una **snapshot de posición neta**:

- las compras son flujos de caja negativos (``monto < 0``) que crean una posición;
- las ventas son flujos de caja positivos (``monto > 0``) que reducen una posición;
- el neto con signo para un ticker es ``sum(monto)``;
- la asignación y la concentración se computan sobre ``abs(neto)`` de tickers no nulos.
"""

from __future__ import annotations

import logging
from collections import defaultdict

from adaptadores_mcp.security import validate_user_id
from portfolio.parser import classify_asset

logger = logging.getLogger(__name__)

# Comprobantes que representan movimientos de efectivo sin posición de título.
# Estas filas se ignoran cuando ``cantidad == 0``.
_CASH_KEYWORDS = ("RECIBO", "COBRO", "ORDEN", "PAGO", "RETENCION", "TRANSFERENCIA", "DIVIDENDOS")


def _is_cash_row(comprobante_tipo: str | None, cantidad: float) -> bool:
    """Devuelve True cuando la fila es un movimiento de solo efectivo sin posición."""
    if cantidad != 0:
        return False
    tipo = (comprobante_tipo or "").upper()
    return any(kw in tipo for kw in _CASH_KEYWORDS)


def _ticker_is_valid(ticker: str | None) -> bool:
    """Devuelve True para tickers que representan una posición de instrumento."""
    if ticker is None:
        return False
    t = ticker.strip()
    return bool(t) and t.upper() != "VARIAS"


def get_portfolio(user_id: str) -> dict:
    """Devuelve las posiciones brutas del portfolio desde la tabla operaciones."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT o.id, o.ticker, o.cantidad, o.precio, o.monto, o.moneda,
                          o.comprobante_tipo, o.fecha_liquidacion, b.name AS broker_name
                   FROM operaciones o
                   LEFT JOIN brokers b ON o.broker_id = b.id
                   WHERE o.user_id = ? OR o.user_id IS NULL
                   ORDER BY o.fecha_liquidacion DESC""",
                (user_id,),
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

        # Snapshot de posición neta: suma con signo de monto por ticker válido.
        net_positions: dict[str, float] = defaultdict(float)
        for r in rows:
            if not _ticker_is_valid(r["ticker"]):
                continue
            if _is_cash_row(r["comprobante_tipo"], float(r["cantidad"]) if r["cantidad"] is not None else 0.0):
                continue
            net_positions[r["ticker"]] += float(r["monto"]) if r["monto"] is not None else 0.0

        # Descarta posiciones cerradas y redondea para presentación.
        net_positions = {
            t: round(v, 2)
            for t, v in net_positions.items()
            if abs(v) > 0
        }

        return {
            "ok": True,
            "data": {
                "positions": positions,
                "count": len(positions),
                "net_positions": net_positions,
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("get_portfolio failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}


def calculate_portfolio_allocation(user_id: str) -> dict:
    """Devuelve el porcentaje de asignación por ticker y por clase de activo."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT o.ticker, o.cantidad, o.monto, o.moneda, o.comprobante_tipo, i.asset_class
                   FROM operaciones o
                   LEFT JOIN instrumentos i ON o.ticker = i.ticker
                   WHERE o.user_id = ? OR o.user_id IS NULL""",
                (user_id,),
            ).fetchall()

        if not rows:
            return {
                "ok": True,
                "data": {"by_ticker": {}, "by_asset_class": {}, "by_currency": {}, "total": 0.0, "net_positions": {}},
                "error": None,
                "meta": {"empty": True},
            }

        # Posición neta con signo por ticker válido (compras negativas, ventas positivas).
        net_positions: dict[str, float] = defaultdict(float)
        ticker_currency: dict[str, str] = {}
        ticker_asset: dict[str, str] = {}

        for r in rows:
            ticker = r["ticker"]
            if not _ticker_is_valid(ticker):
                continue
            cantidad = float(r["cantidad"]) if r["cantidad"] is not None else 0.0
            if _is_cash_row(r["comprobante_tipo"], cantidad):
                continue

            monto = float(r["monto"]) if r["monto"] is not None else 0.0
            net_positions[ticker] += monto
            ticker_currency.setdefault(ticker, r["moneda"] or "USD")
            # Prefiere asset_class explícito de la DB; fallback a heurística del parser.
            asset_class = r["asset_class"] or classify_asset(ticker)
            ticker_asset[ticker] = asset_class

        # Descarta posiciones cerradas (neto abs == 0).
        net_positions = {t: v for t, v in net_positions.items() if abs(v) > 0}
        if not net_positions:
            return {
                "ok": True,
                "data": {"by_ticker": {}, "by_asset_class": {}, "by_currency": {}, "total": 0.0, "net_positions": {}},
                "error": None,
                "meta": {"empty": True},
            }

        total = sum(abs(v) for v in net_positions.values())

        by_ticker: dict[str, float] = defaultdict(float)
        by_asset: dict[str, float] = defaultdict(float)
        by_currency: dict[str, float] = defaultdict(float)

        for ticker, net in net_positions.items():
            weight = abs(net)
            by_ticker[ticker] = weight
            by_asset[ticker_asset.get(ticker, "unknown")] += weight
            by_currency[ticker_currency.get(ticker, "USD")] += weight

        return {
            "ok": True,
            "data": {
                "by_ticker": {k: round(v / total * 100, 2) for k, v in by_ticker.items()},
                "by_asset_class": {k: round(v / total * 100, 2) for k, v in by_asset.items()},
                "by_currency": {k: round(v / total * 100, 2) for k, v in by_currency.items()},
                "total": round(total, 2),
                "net_positions": {k: round(v, 2) for k, v in net_positions.items()},
            },
            "error": None,
            "meta": {},
        }
    except Exception as exc:
        logger.exception("calculate_portfolio_allocation failed")
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}


def analyze_concentration(user_id: str, threshold: float = 0.20) -> dict:
    """Devuelve las top-5 posiciones de concentración y marca las que superan *threshold*."""
    try:
        validate_user_id(user_id)
    except PermissionError as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT ticker, cantidad, monto, comprobante_tipo
                   FROM operaciones
                   WHERE monto IS NOT NULL AND (user_id = ? OR user_id IS NULL)""",
                (user_id,),
            ).fetchall()

        # Posición neta con signo por ticker válido.
        net_positions: dict[str, float] = defaultdict(float)
        for r in rows:
            ticker = r["ticker"]
            if not _ticker_is_valid(ticker):
                continue
            cantidad = float(r["cantidad"]) if r["cantidad"] is not None else 0.0
            if _is_cash_row(r["comprobante_tipo"], cantidad):
                continue
            net_positions[ticker] += float(r["monto"])

        # Descarta posiciones cerradas y ordena por valor absoluto.
        active = [(t, v) for t, v in net_positions.items() if abs(v) > 0]
        if not active:
            return {
                "ok": True,
                "data": {"top_5": [], "flags": [], "concentration_warning": False},
                "error": None,
                "meta": {"empty": True},
            }

        active.sort(key=lambda item: abs(item[1]), reverse=True)
        grand_total = sum(abs(v) for _, v in active)

        top_5 = [
            {
                "ticker": ticker,
                "net_monto": round(net, 2),
                "monto": round(abs(net), 2),
                "pct": round(abs(net) / grand_total * 100, 2),
            }
            for ticker, net in active[:5]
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
