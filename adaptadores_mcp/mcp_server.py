"""In-process MCP server — tool registry and dispatch layer.

Exposes financial tools with JSON schemas for discovery and
validated execution via Pydantic input models.
"""

from __future__ import annotations

import logging
from typing import Any

from adaptadores_mcp import schemas
from adaptadores_mcp.security import validate_user_id
from adaptadores_mcp.tools import indicators, quotes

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
]

# ── dispatch map ────────────────────────────────────────────────────────────

_DISPATCH: dict[str, Any] = {
    "get_quote": quotes.get_quote,
    "calculate_indicators": indicators.calculate_indicators,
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
