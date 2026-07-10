"""Comparison tool — side-by-side analysis of two instruments."""

from __future__ import annotations

import logging

import yfinance as yf

from adaptadores_mcp.security import sanitise_ticker, validate_user_id

logger = logging.getLogger(__name__)


def compare_instruments(instrument_a: str, instrument_b: str, user_id: str) -> dict:
    """Return a structured side-by-side comparison of two tickers.

    Uses yfinance to fetch: price, currency, market cap, sector, PE ratio,
    and 52-week range for both instruments.
    """
    try:
        a = sanitise_ticker(instrument_a)
        b = sanitise_ticker(instrument_b)
        validate_user_id(user_id)
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    try:
        tka = yf.Ticker(a)
        tkb = yf.Ticker(b)
        info_a = tka.info or {}
        info_b = tkb.info or {}

        def _extract(info: dict) -> dict:
            return {
                "price": info.get("regularMarketPrice") or info.get("currentPrice"),
                "currency": info.get("currency", "USD"),
                "market_cap": info.get("marketCap"),
                "sector": info.get("sector"),
                "pe_ratio": info.get("trailingPE"),
                "52w_high": info.get("fiftyTwoWeekHigh"),
                "52w_low": info.get("fiftyTwoWeekLow"),
                "name": info.get("shortName") or info.get("longName"),
            }

        comparison = {
            a: _extract(info_a),
            b: _extract(info_b),
        }

        return {"ok": True, "data": comparison, "error": None, "meta": {"source": "yfinance"}}
    except Exception as exc:
        logger.exception("compare_instruments failed for %s vs %s", instrument_a, instrument_b)
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}
