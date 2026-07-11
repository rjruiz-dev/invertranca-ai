"""Technical scenario generator — bullish, base, and bearish projections.

Generates conditional what-if scenarios based on technical indicators.
Each scenario is labelled as an *educational hypothesis*, never a
recommendation.  When course PDFs are not ingested, the output carries
a ``borrador / no verificado`` disclaimer.

Design: built-in methodology using EMA, RSI, MACD as fallback logic.
When PDFs are available, the agent enriches scenarios with course
methodology via the RAG pipeline (§5 of the technical-scenarios spec).
"""

from __future__ import annotations

import logging
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

DRAFT_LABEL = "borrador / no verificado con material del curso"
"""Display label shown when course PDFs are not yet indexed."""


def _format_price(value: float | None, ticker: str = "") -> str:
    """Format a price value for display (ARS or USD depending on ticker)."""
    if value is None:
        return "N/D"
    currency = "ARS" if ticker.upper() in ("GGAL", "YPFD", "BMA", "PAM", "TEO") else "USD"
    return f"{currency} {value:,.2f}"


def _trend_from_emas(ema20: float | None, ema50: float | None, ema200: float | None) -> str:
    """Classify trend direction from EMA alignment.

    Returns one of: ``"up"``, ``"down"``, ``"mixed"``.
    """
    if ema20 is None or ema50 is None:
        return "mixed"
    if ema200 is not None:
        if ema20 > ema50 > ema200:
            return "up"
        if ema20 < ema50 < ema200:
            return "down"
        # EMAs are crossed (not aligned) → mixed
        return "mixed"
    if ema20 > ema50:
        return "up"
    return "down"


def _momentum_label(rsi14: float | None) -> str:
    """RSI-based momentum description."""
    if rsi14 is None:
        return "sin datos de momentum"
    if rsi14 > 70:
        return "sobrecompra (sobrecomprado)"
    if rsi14 < 30:
        return "sobreventa (sobrevendido)"
    if rsi14 > 50:
        return "momentum positivo moderado"
    return "momentum negativo moderado"


def _macd_signal(macd_line: float | None, signal_line: float | None) -> str:
    """Interpret MACD crossover signal."""
    if macd_line is None or signal_line is None:
        return ""
    if macd_line > signal_line:
        return "MACD por encima de la señal → sesgo alcista"
    return "MACD por debajo de la señal → sesgo bajista"


# ── public API ───────────────────────────────────────────────────────────


def is_rag_available() -> bool:
    """Check whether course PDFs have been ingested.

    Returns ``True`` when the ChromaDB collection has at least one document.
    """
    try:
        from retrieval.embedder import get_embedder
        from retrieval.vector_store import get_collection

        embedder = get_embedder()
        collection = get_collection(embedder)
        count = collection._collection.count()
        return count > 0
    except Exception:
        logger.debug("RAG availability check failed — assuming no PDFs indexed")
        return False


def generate_scenarios(
    ticker: str,
    indicators: dict[str, Any],
) -> dict[str, Any]:
    """Produce bullish, base, and bearish scenarios from indicator data.

    Args:
        ticker: The CEDEAR or underlying ticker symbol.
        indicators: Dict from ``calculate_indicators`` with keys
            ``ema_20``, ``ema_50``, ``ema_200``, ``rsi_14``,
            ``macd_line``, ``signal_line``, ``histogram``,
            ``atr_14``, ``volume``, ``timeframe``, ``calc_date``.

    Returns:
        A dict with keys ``ticker``, ``label``, ``indicators_summary``,
        and a ``scenarios`` list containing three scenario entries.
    """
    ema20: float | None = indicators.get("ema_20")
    ema50: float | None = indicators.get("ema_50")
    ema200: float | None = indicators.get("ema_200")
    rsi14: float | None = indicators.get("rsi_14")
    macd_line: float | None = indicators.get("macd_line")
    signal_line: float | None = indicators.get("signal_line")
    atr14: float | None = indicators.get("atr_14")
    timeframe: str = indicators.get("timeframe", "1d")

    trend = _trend_from_emas(ema20, ema50, ema200)
    momentum = _momentum_label(rsi14)
    macd_note = _macd_signal(macd_line, signal_line)

    # Determine whether we show the draft label
    label = "" if is_rag_available() else DRAFT_LABEL

    # ── build scenarios ────────────────────────────────────────────────
    scenarios = [
        {
            "type": "alcista",
            "thesis": _bullish_thesis(trend, momentum, macd_note),
            "confirmation": _bullish_confirmation(ema20, ema50, trend),
            "invalidation": _bullish_invalidation(ema20, atr14),
            "risk_max": f"{_format_price(_stop_loss_bullish(ema20, atr14), ticker)}",
            "objective": _bullish_objective(ema20, atr14, ticker),
            "portfolio_impact": (
                "Un escenario alcista favorecería posiciones largas en "
                f"{ticker}. Si el CEDEAR representa más del 20% de tu "
                "cartera, considerá si la concentración es intencional."
            ),
        },
        {
            "type": "base",
            "thesis": (
                f"Escenario lateral / de consolidación en timeframe {timeframe}. "
                f"El precio se mantiene entre EMA 20 ({_format_price(ema20, ticker)}) "
                f"y EMA 50 ({_format_price(ema50, ticker)}) sin definir tendencia. "
                f"{momentum}. "
                f"{macd_note}.".rstrip()
            ),
            "confirmation": "Ruptura clara del rango lateral con volumen creciente.",
            "invalidation": (
                f"Caída con volumen por debajo de EMA 200 "
                f"({_format_price(ema200, ticker)}) si existe, "
                f"o por debajo del mínimo del rango."
            ),
            "risk_max": f"{_format_price(_stop_loss_neutral(ema20, atr14), ticker)}",
            "objective": (
                "Mantener posición actual. Esperar confirmación de ruptura "
                "antes de agregar o reducir exposición."
            ),
            "portfolio_impact": (
                "En un escenario lateral, la cartera no sufre cambios bruscos. "
                "Podés aprovechar para revisar alertas y tesis abiertas."
            ),
        },
        {
            "type": "bajista",
            "thesis": _bearish_thesis(trend, momentum, macd_note),
            "confirmation": _bearish_confirmation(ema50, atr14, ticker),
            "invalidation": _bearish_invalidation(ema20, ema50),
            "risk_max": f"{_format_price(_stop_loss_bearish(ema50, atr14), ticker)}",
            "objective": _bearish_objective(ema50, atr14, ticker),
            "portfolio_impact": (
                "Un escenario bajista reduciría el valor de posiciones largas en "
                f"{ticker}. Verificá si tenés alertas de precio configuradas "
                "y revisá tus hipótesis abiertas para este activo."
            ),
        },
    ]

    result: dict[str, Any] = {
        "ticker": ticker,
        "timeframe": timeframe,
        "label": label,
        "indicators_summary": {
            "ema_20": _format_price(ema20, ticker),
            "ema_50": _format_price(ema50, ticker),
            "ema_200": _format_price(ema200, ticker),
            "rsi_14": f"{rsi14:.1f}" if rsi14 is not None else "N/D",
            "atr_14": _format_price(atr14, ticker),
            "trend": trend,
            "momentum": momentum,
            "macd_signal": macd_note,
            "calc_date": indicators.get("calc_date", ""),
        },
        "scenarios": scenarios,
    }
    return result


# ── scenario builders ────────────────────────────────────────────────────


def _bullish_thesis(trend: str, momentum: str, macd_note: str) -> str:
    parts = ["Tendencia alcista con soporte en EMAs crecientes."]
    if trend == "up":
        parts.append("EMAs alineadas en orden ascendente (20 > 50 > 200), estructura técnica favorable.")
    elif trend == "mixed":
        parts.append("Aunque las EMAs no están completamente alineadas, el sesgo es positivo.")
    parts.append(momentum + ".")
    if macd_note:
        parts.append(macd_note + ".")
    return " ".join(parts)


def _bullish_confirmation(ema20: float | None, ema50: float | None, trend: str) -> str:
    if ema20 is None or ema50 is None:
        return "Cierre diario por encima de la resistencia inmediata con volumen superior al promedio."
    if trend == "up":
        return f"Cierre diario por encima de {_format_price(max(ema20, ema50))} con volumen creciente."
    return f"Superación de EMA 50 ({_format_price(ema50)}) y posterior confirmación con volumen."


def _bullish_invalidation(ema20: float | None, atr14: float | None) -> str:
    if ema20 is None:
        return "Pérdida del último soporte relevante en gráfico diario."
    if atr14 is not None and atr14 > 0:
        inval = ema20 - (atr14 * 1.5)
        return f"Cierre diario por debajo de {_format_price(inval)} (EMA 20 – 1.5× ATR)."
    return f"Cierre diario por debajo de EMA 20 ({_format_price(ema20)})."


def _stop_loss_bullish(ema20: float | None, atr14: float | None) -> float | None:
    if ema20 is None or atr14 is None or atr14 <= 0:
        return ema20
    return round(ema20 - (atr14 * 2.0), 2)


def _bullish_objective(ema20: float | None, atr14: float | None, ticker: str) -> str:
    if ema20 is None or atr14 is None or atr14 <= 0:
        return "Determinar con análisis de resistencias en gráfico diario."
    obj = ema20 + (atr14 * 3.0)
    return f"Primer objetivo: {_format_price(round(obj, 2), ticker)} (EMA 20 + 3× ATR)."


def _bearish_thesis(trend: str, momentum: str, macd_note: str) -> str:
    parts = ["Tendencia bajista con presión vendedora."]
    if trend == "down":
        parts.append("EMAs en orden descendente (20 < 50 < 200), estructura técnica débil.")
    elif trend == "mixed":
        parts.append("Las EMAs muestran señales mixtas pero predomina la presión bajista.")
    parts.append(momentum + ".")
    if macd_note:
        parts.append(macd_note + ".")
    return " ".join(parts)


def _bearish_confirmation(ema50: float | None, atr14: float | None, ticker: str) -> str:
    if ema50 is None:
        return "Cierre diario por debajo del soporte inmediato con volumen creciente."
    return f"Cierre diario por debajo de {_format_price(ema50, ticker)} (EMA 50) con volumen superior al promedio."


def _bearish_invalidation(ema20: float | None, ema50: float | None) -> str:
    if ema20 is not None and ema50 is not None:
        return f"Recuperación y cierre diario por encima de EMA 20 ({_format_price(ema20)}) con volumen."
    return "Recuperación del último máximo relevante en gráfico diario."


def _stop_loss_bearish(ema50: float | None, atr14: float | None) -> float | None:
    if ema50 is None or atr14 is None or atr14 <= 0:
        return ema50
    return round(ema50 + (atr14 * 2.0), 2)


def _bearish_objective(ema50: float | None, atr14: float | None, ticker: str) -> str:
    if ema50 is None or atr14 is None or atr14 <= 0:
        return "Determinar con análisis de soportes en gráfico diario."
    obj = ema50 - (atr14 * 3.0)
    return f"Primer objetivo bajista: {_format_price(max(round(obj, 2), 0.01), ticker)} (EMA 50 – 3× ATR)."


def _stop_loss_neutral(ema20: float | None, atr14: float | None) -> float | None:
    if ema20 is None or atr14 is None or atr14 <= 0:
        return ema20
    return round(ema20 - (atr14 * 2.0), 2)
