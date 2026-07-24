"""In-process MCP server — tool registry and dispatch layer.

Exposes financial tools with JSON schemas for discovery and
validated execution via Pydantic input models.
"""

from __future__ import annotations

import logging
from typing import Any

from adaptadores_mcp import schemas
from adaptadores_mcp.security import validate_user_id
from adaptadores_mcp.tools import alerts, comparison, indicators, portfolio, quotes, thesis

logger = logging.getLogger(__name__)

# ── tool definition (name, description, JSON schema) ──────────────────────

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_quote",
        "description": "Return the latest available price for a U.S. underlying ticker. Reads from SQLite cache first; fetches live from yfinance on miss.",
        "inputSchema": schemas.QuoteInput.model_json_schema(),
    },
    {
        "name": "calculate_indicators",
        "description": "Calculate EMA 20/50/200, RSI 14, MACD, ATR, and volume for a ticker and timeframe (1d/1wk/1mo).",
        "inputSchema": schemas.IndicatorInput.model_json_schema(),
    },
    {
        "name": "get_portfolio",
        "description": "Return raw portfolio positions from the operaciones table.",
        "inputSchema": schemas.PortfolioInput.model_json_schema(),
    },
    {
        "name": "calculate_portfolio_allocation",
        "description": "Return portfolio allocation percentages by ticker, asset class, and currency.",
        "inputSchema": schemas.PortfolioInput.model_json_schema(),
    },
    {
        "name": "analyze_concentration",
        "description": "Analyze portfolio concentration — top-5 positions and risk flags above a configurable threshold.",
        "inputSchema": schemas.ConcentrationInput.model_json_schema(),
    },
    {
        "name": "create_alert",
        "description": "Create a price alert with condition ('>' or '<') and target price. Stored in SQLite.",
        "inputSchema": schemas.AlertInput.model_json_schema(),
    },
    {
        "name": "evaluate_alerts",
        "description": "Evaluate all active price alerts against the latest cached quotes and mark triggered alerts.",
        "inputSchema": schemas.AlertEvaluateInput.model_json_schema(),
    },
    {
        "name": "create_thesis",
        "description": "Create an investment thesis record (bullish/bearish/neutral) with target price and rationale.",
        "inputSchema": schemas.ThesisInput.model_json_schema(),
    },
    {
        "name": "close_thesis",
        "description": "Close an open thesis and compare predicted vs actual price.",
        "inputSchema": schemas.CloseThesisInput.model_json_schema(),
    },
    {
        "name": "list_theses",
        "description": "List investment theses, optionally filtered by status (open/closed).",
        "inputSchema": schemas.ListThesisInput.model_json_schema(),
    },
    {
        "name": "compare_instruments",
        "description": "Return a structured side-by-side comparison of two instruments using yfinance data.",
        "inputSchema": schemas.CompareInput.model_json_schema(),
    },
]

# ── dispatch map ────────────────────────────────────────────────────────────

_DISPATCH: dict[str, Any] = {
    "get_quote": quotes.get_quote,
    "calculate_indicators": indicators.calculate_indicators,
    "get_portfolio": portfolio.get_portfolio,
    "calculate_portfolio_allocation": portfolio.calculate_portfolio_allocation,
    "analyze_concentration": portfolio.analyze_concentration,
    "create_alert": alerts.create_alert,
    "evaluate_alerts": alerts.evaluate_alerts,
    "create_thesis": thesis.create_thesis,
    "close_thesis": thesis.close_thesis,
    "list_theses": thesis.list_theses,
    "compare_instruments": comparison.compare_instruments,
}


# ── public API ──────────────────────────────────────────────────────────────


def list_tools() -> list[dict[str, Any]]:
    """Return the full tool registry (names, descriptions, JSON schemas)."""
    return _TOOLS


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate arguments with Pydantic and dispatch to the matching tool.

    Returns the standard MCP contract: {ok, data, error, meta}.
    """
    if name not in _DISPATCH:
        return {"ok": False, "data": None, "error": f"unknown tool: {name!r}", "meta": {}}

    # Map tool name to its Pydantic schema for validation
    schema_map: dict[str, type] = {
        "get_quote": schemas.QuoteInput,
        "calculate_indicators": schemas.IndicatorInput,
        "get_portfolio": schemas.PortfolioInput,
        "calculate_portfolio_allocation": schemas.PortfolioInput,
        "analyze_concentration": schemas.ConcentrationInput,
        "create_alert": schemas.AlertInput,
        "evaluate_alerts": schemas.AlertEvaluateInput,
        "create_thesis": schemas.ThesisInput,
        "close_thesis": schemas.CloseThesisInput,
        "list_theses": schemas.ListThesisInput,
        "compare_instruments": schemas.CompareInput,
    }

    schema_cls = schema_map.get(name)
    if schema_cls is not None:
        try:
            validated = schema_cls(**arguments)
            args = validated.model_dump()
        except Exception as exc:
            return {"ok": False, "data": None, "error": f"validation error: {exc}", "meta": {}}
    else:
        args = dict(arguments)

    fn = _DISPATCH[name]
    try:
        return fn(**args)
    except Exception as exc:
        logger.exception("Tool %s raised unhandled exception", name)
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}
