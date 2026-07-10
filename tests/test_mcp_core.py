"""Unit tests for MCP Core Tools (Phase 3a).

Covers: tool registry, security, RBAC, validation, quotes, and indicators.
Uses a temporary SQLite database and mocked yfinance calls.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ── Import after path setup ────────────────────────────────────────────────
from adaptadores_mcp.mcp_server import call_tool, list_tools
from adaptadores_mcp.security import sanitise_ticker, validate_user_id
from adaptadores_mcp.tools.indicators import _ema, _rsi, calculate_indicators
from adaptadores_mcp.tools.quotes import get_quote

import pandas as pd

# ── fixtures ───────────────────────────────────────────────────────────────


@pytest.fixture
def temp_db(monkeypatch):
    """Create a temporary SQLite database with the full schema and patch settings."""
    schema_path = Path(__file__).resolve().parent.parent / "data" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    conn = sqlite3.connect(db_path)
    conn.executescript(schema)
    conn.commit()
    conn.close()

    # Patch settings.SQLITE_PATH on the Pydantic model instance
    from config.settings import settings as _settings

    monkeypatch.setattr(_settings, "SQLITE_PATH", db_path)

    yield db_path

    Path(db_path).unlink(missing_ok=True)


# ═══════════════════════════════════════════════════════════════════════════
# Tool Registry
# ═══════════════════════════════════════════════════════════════════════════


class TestToolRegistry:
    def test_lists_core_tools(self):
        tools = list_tools()
        names = {t["name"] for t in tools}
        required = {"get_quote", "calculate_indicators"}
        assert required.issubset(names), f"Missing tools: {required - names}"

    def test_every_tool_has_name_and_schema(self):
        tools = list_tools()
        for t in tools:
            assert "name" in t
            assert "description" in t
            assert "inputSchema" in t
            assert "properties" in t["inputSchema"], f"{t['name']} schema missing properties"


# ═══════════════════════════════════════════════════════════════════════════
# Security
# ═══════════════════════════════════════════════════════════════════════════


class TestSecurity:
    def test_demo_user_accepted(self):
        validate_user_id("demo")  # should not raise

    def test_unknown_user_rejected(self):
        with pytest.raises(PermissionError, match="unauthorized"):
            validate_user_id("admin")

    def test_empty_user_rejected(self):
        with pytest.raises(PermissionError, match="unauthorized"):
            validate_user_id("")

    def test_sanitise_ticker_uppercases(self):
        assert sanitise_ticker("  meta ") == "META"

    def test_sanitise_ticker_empty_raises(self):
        with pytest.raises(ValueError, match="ticker is required"):
            sanitise_ticker("   ")


# ═══════════════════════════════════════════════════════════════════════════
# RBAC across core tools
# ═══════════════════════════════════════════════════════════════════════════


class TestRBAC:
    @pytest.mark.parametrize(
        "tool,args",
        [
            ("get_quote", {"ticker": "META", "user_id": "hacker"}),
            ("calculate_indicators", {"ticker": "META", "user_id": "hacker"}),
        ],
    )
    def test_rbac_rejects_unauthorized_for_every_tool(self, tool, args, temp_db):
        r = call_tool(tool, args)
        assert r["ok"] is False, f"{tool} should reject unauthorized user"
        assert "unauthorized" in r["error"].lower()


# ═══════════════════════════════════════════════════════════════════════════
# Validation
# ═══════════════════════════════════════════════════════════════════════════


class TestValidation:
    def test_empty_ticker_rejected(self):
        r = call_tool("get_quote", {"ticker": "", "user_id": "demo"})
        assert r["ok"] is False
        assert "error" in r

    def test_bad_timeframe_rejected(self):
        r = call_tool("calculate_indicators", {"ticker": "META", "timeframe": "1h", "user_id": "demo"})
        assert r["ok"] is False

    def test_unknown_tool(self):
        r = call_tool("nonexistent", {})
        assert r["ok"] is False
        assert "unknown tool" in r["error"]


# ═══════════════════════════════════════════════════════════════════════════
# Quotes
# ═══════════════════════════════════════════════════════════════════════════


class TestQuotes:
    def test_cached_read_avoids_yfinance(self, temp_db):
        """Insert a fresh cache row and verify get_quote returns it without calling yfinance."""
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        import sqlite3

        conn = sqlite3.connect(temp_db)
        conn.execute(
            "INSERT INTO price_cache (ticker, price, currency, last_update, ttl_seconds) VALUES (?, ?, ?, ?, ?)",
            ("META", 500.0, "USD", now, 300),
        )
        conn.commit()
        conn.close()

        r = get_quote("META", user_id="demo")
        assert r["ok"] is True
        assert r["data"]["price"] == 500.0
        assert r["data"]["currency"] == "USD"
        assert r["data"]["source"] == "cache"

    def test_no_cache_falls_back_to_yfinance(self, temp_db):
        """When cache is empty, yfinance should be called."""
        with patch("adaptadores_mcp.tools.quotes.yf.Ticker") as mock_ticker:
            mock_info = {
                "regularMarketPrice": 520.0,
                "currency": "USD",
            }
            mock_tk = MagicMock()
            mock_tk.info = mock_info
            mock_ticker.return_value = mock_tk

            r = get_quote("META", user_id="demo")
            assert r["ok"] is True
            assert r["data"]["price"] == 520.0
            assert r["data"]["source"] == "yfinance"

    def test_rejects_empty_ticker(self):
        r = get_quote("   ", user_id="demo")
        assert r["ok"] is False

    def test_quote_error_on_yfinance_failure(self, temp_db):
        with patch("adaptadores_mcp.tools.quotes.yf.Ticker", side_effect=Exception("Network error")):
            r = get_quote("META", user_id="demo")
            assert r["ok"] is False
            assert "Network error" in r["error"]


# ═══════════════════════════════════════════════════════════════════════════
# Indicators
# ═══════════════════════════════════════════════════════════════════════════


class TestIndicators:
    def test_ema_calculation(self):
        prices = pd.Series([10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20], dtype=float)
        ema5 = _ema(prices, 5)
        assert len(ema5) == len(prices)
        assert not ema5.isna().all()

    def test_rsi_calculation(self):
        prices = pd.Series(
            [44.0, 44.3, 44.6, 44.2, 44.5, 45.0, 45.5, 45.2, 45.8, 46.0,
             45.5, 45.3, 44.8, 44.0, 43.5, 44.0, 44.5, 45.0, 45.5, 46.0],
            dtype=float,
        )
        rsi = _rsi(prices, 14)
        assert len(rsi) == len(prices)
        assert not pd.isna(rsi.iloc[-1])

    def test_calculate_indicators_mocked(self, temp_db):
        """Verify indicators returns structured data with mocked yfinance."""
        dates = pd.date_range("2026-01-01", periods=300, freq="B")
        df = pd.DataFrame(
            {
                "Open": 100.0,
                "High": 102.0,
                "Low": 98.0,
                "Close": [100.0 + i * 0.1 for i in range(300)],
                "Volume": [1_000_000] * 300,
            },
            index=dates,
        )

        from adaptadores_mcp.tools import indicators as ind_mod

        with patch.object(ind_mod.yf, "Ticker") as mock_ticker:
            mock_tk = MagicMock()
            mock_tk.history.return_value = df
            mock_ticker.return_value = mock_tk

            r = calculate_indicators("META", "1d", user_id="demo")
            assert r["ok"] is True
            assert r["data"]["ticker"] == "META"
            assert r["data"]["ema_20"] is not None
            assert r["data"]["rsi_14"] is not None
            assert r["data"]["macd_line"] is not None
            assert r["data"]["volume"] is not None

    def test_rejects_empty_timeframe(self):
        r = call_tool("calculate_indicators", {"ticker": "META", "timeframe": "5m", "user_id": "demo"})
        assert r["ok"] is False
