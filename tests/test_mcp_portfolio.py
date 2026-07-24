"""Unit tests for MCP Portfolio Tools (Phase 3b).

Covers: portfolio, alerts, thesis, and comparison tools.
Uses a temporary SQLite database and mocked yfinance calls.
Depends on the core infrastructure registered by PR 3a.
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
from adaptadores_mcp.tools.alerts import create_alert, evaluate_alerts
from adaptadores_mcp.tools.comparison import compare_instruments
from adaptadores_mcp.tools.portfolio import (
    analyze_concentration,
    calculate_portfolio_allocation,
    get_portfolio,
)
from adaptadores_mcp.tools.thesis import close_thesis, create_thesis, list_theses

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


@pytest.fixture
def seed_operaciones(temp_db):
    """Insert sample operaciones for portfolio tests."""
    import sqlite3

    conn = sqlite3.connect(temp_db)
    conn.execute("INSERT INTO brokers (id, name) VALUES (1, 'Bullmarket')")
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    rows = [
        (1, now, "Compra", "C-001", "META", 10, 500, 5000, "USD"),
        (1, now, "Compra", "C-002", "SPY", 5, 450, 2250, "USD"),
        (1, now, "Compra", "C-003", "GGAL", 100, 20, 2000, "ARS"),
        (1, now, "Compra", "C-004", "AAPL", 15, 180, 2700, "USD"),
    ]
    conn.executemany(
        "INSERT INTO operaciones (broker_id, fecha_liquidacion, comprobante_tipo, numero_comprobante, ticker, cantidad, precio, monto, moneda) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.execute(
        "INSERT INTO instrumentos (ticker, nombre, asset_class) VALUES ('META', 'Meta Platforms', 'equity')"
    )
    conn.execute(
        "INSERT INTO instrumentos (ticker, nombre, asset_class) VALUES ('SPY', 'S&P 500 ETF', 'equity')"
    )
    conn.execute(
        "INSERT INTO instrumentos (ticker, nombre, asset_class) VALUES ('GGAL', 'Grupo Galicia', 'cedear')"
    )
    conn.execute(
        "INSERT INTO instrumentos (ticker, nombre, asset_class) VALUES ('AAPL', 'Apple Inc', 'equity')"
    )
    conn.commit()
    conn.close()
    return temp_db


@pytest.fixture
def seed_net_positions(temp_db):
    """Insert signed operations to validate net-position calculation.

    Mirrors real Bullmarket sign convention: buys have negative ``monto``,
    sells have positive ``monto``."""
    import sqlite3

    conn = sqlite3.connect(temp_db)
    conn.execute("INSERT INTO brokers (id, name) VALUES (1, 'Bullmarket')")
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    rows = [
        # full buy/sell round-trip on META at the same price → net position should be 0
        (1, now, "COMPRA NORMAL", "C-001", "META", 10, 500, -5000, "USD"),
        (1, now, "VENTA", "V-001", "META", 10, 500, 5000, "USD"),
        # partial sell on SPY → net position remains negative
        (1, now, "COMPRA NORMAL", "C-002", "SPY", 5, 450, -2250, "USD"),
        (1, now, "VENTA", "V-002", "SPY", 2, 460, 920, "USD"),
        # VARIAS and cash rows must be ignored in position calculation
        (1, now, "COMPRA CAUCION CONTADO", "CC-001", "VARIAS", 100, 3500, -350000, "ARS"),
        (1, now, "RECIBO DE COBRO", "RC-001", None, 0, 0, 600000, "ARS"),
        # known bond + equity
        (1, now, "COMPRA NORMAL", "C-003", "GD41", 1, 100000, -100000, "ARS"),
        (1, now, "COMPRA NORMAL", "C-004", "YPFD", 100, 2000, -200000, "ARS"),
    ]
    conn.executemany(
        "INSERT INTO operaciones (broker_id, fecha_liquidacion, comprobante_tipo, numero_comprobante, ticker, cantidad, precio, monto, moneda) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.execute(
        "INSERT INTO instrumentos (ticker, nombre, asset_class) VALUES ('META', 'Meta Platforms', 'equity')"
    )
    conn.execute(
        "INSERT INTO instrumentos (ticker, nombre, asset_class) VALUES ('SPY', 'S&P 500 ETF', 'equity')"
    )
    conn.commit()
    conn.close()
    return temp_db


# ═══════════════════════════════════════════════════════════════════════════
# Tool Registry
# ═══════════════════════════════════════════════════════════════════════════


class TestToolRegistry:
    def test_lists_all_eleven_tools(self):
        tools = list_tools()
        names = {t["name"] for t in tools}
        required = {
            "get_quote",
            "calculate_indicators",
            "get_portfolio",
            "calculate_portfolio_allocation",
            "analyze_concentration",
            "create_alert",
            "evaluate_alerts",
            "create_thesis",
            "close_thesis",
            "list_theses",
            "compare_instruments",
        }
        assert required.issubset(names), f"Missing tools: {required - names}"
        assert len(names) == 11, f"Expected 11 tools, got {len(names)}"

    def test_portfolio_tools_present(self):
        tools = list_tools()
        names = {t["name"] for t in tools}
        portfolio_tools = {
            "get_portfolio",
            "calculate_portfolio_allocation",
            "analyze_concentration",
            "create_alert",
            "evaluate_alerts",
            "create_thesis",
            "compare_instruments",
        }
        assert portfolio_tools.issubset(names), f"Missing portfolio tools: {portfolio_tools - names}"


# ═══════════════════════════════════════════════════════════════════════════
# RBAC across portfolio tools
# ═══════════════════════════════════════════════════════════════════════════


class TestRBAC:
    @pytest.mark.parametrize(
        "tool,args",
        [
            ("get_portfolio", {"user_id": "hacker"}),
            ("calculate_portfolio_allocation", {"user_id": "hacker"}),
            ("analyze_concentration", {"user_id": "hacker"}),
            ("create_alert", {"ticker": "SPY", "condition": ">", "target_price": 500, "user_id": "hacker"}),
            ("evaluate_alerts", {"user_id": "hacker"}),
            ("create_thesis", {"ticker": "META", "prediction": "bullish", "target_price": 500, "rationale": "test", "user_id": "hacker"}),
            ("compare_instruments", {"ticker_a": "GGAL", "ticker_b": "BBAR", "user_id": "hacker"}),
        ],
    )
    def test_rbac_rejects_unauthorized_for_portfolio_tools(self, tool, args, temp_db):
        r = call_tool(tool, args)
        assert r["ok"] is False, f"{tool} should reject unauthorized user"
        assert "unauthorized" in r["error"].lower()


# ═══════════════════════════════════════════════════════════════════════════
# Validation (portfolio-specific)
# ═══════════════════════════════════════════════════════════════════════════


class TestValidation:
    def test_bad_condition_rejected(self):
        r = call_tool("create_alert", {"ticker": "SPY", "condition": "=", "target_price": 500, "user_id": "demo"})
        assert r["ok"] is False
        assert "error" in r

    def test_bad_prediction_rejected(self):
        r = call_tool("create_thesis", {"ticker": "META", "prediction": "maybe", "target_price": 500, "rationale": "test", "user_id": "demo"})
        assert r["ok"] is False

    def test_negative_target_price_rejected(self):
        r = call_tool("create_alert", {"ticker": "SPY", "condition": ">", "target_price": -10, "user_id": "demo"})
        assert r["ok"] is False


# ═══════════════════════════════════════════════════════════════════════════
# Portfolio
# ═══════════════════════════════════════════════════════════════════════════


class TestPortfolio:
    def test_get_portfolio_returns_positions(self, seed_operaciones):
        r = get_portfolio(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["count"] == 4
        tickers = {p["ticker"] for p in r["data"]["positions"]}
        assert "META" in tickers

    def test_allocation_calculates_pcts(self, seed_operaciones):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["total"] > 0
        assert "META" in r["data"]["by_ticker"]
        # META: 5000 / (5000+2250+2000+2700) = 5000/11950 ≈ 41.84%
        assert abs(r["data"]["by_ticker"]["META"] - 41.84) < 0.5
        # Check currency allocation
        assert "USD" in r["data"]["by_currency"]
        assert "ARS" in r["data"]["by_currency"]

    def test_concentration_detects_risk(self, seed_operaciones):
        r = analyze_concentration(user_id="demo", threshold=0.15)
        assert r["ok"] is True
        assert len(r["data"]["top_5"]) > 0
        top_ticker = r["data"]["top_5"][0]["ticker"]
        assert top_ticker == "META"  # highest monto
        # META at ~41.84% > 15% → should flag
        assert r["data"]["concentration_warning"] is True
        assert len(r["data"]["flags"]) > 0

    def test_empty_portfolio_graceful(self, temp_db):
        r = get_portfolio(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["count"] == 0

    def test_empty_allocation_graceful(self, temp_db):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["total"] == 0.0

    def test_empty_concentration_graceful(self, temp_db):
        r = analyze_concentration(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["top_5"] == []


# ═══════════════════════════════════════════════════════════════════════════
# Net-position calculation
# ═══════════════════════════════════════════════════════════════════════════


class TestNetPositions:
    """Buy and sell flows must cancel out; VARIAS and cash rows are ignored."""

    def test_net_buy_and_sell_cancel_out(self, seed_net_positions):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        # META is no longer in the net snapshot because its position is closed.
        assert "META" not in r["data"]["net_positions"]
        assert "META" not in r["data"]["by_ticker"]

    def test_partial_sell_keeps_net_position(self, seed_net_positions):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        # SPY: -2250 + 920 = -1330
        assert r["data"]["net_positions"]["SPY"] == -1330
        assert r["data"]["by_ticker"]["SPY"] == pytest.approx(1330 / r["data"]["total"] * 100, 0.01)

    def test_varias_is_ignored(self, seed_net_positions):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        assert "VARIAS" not in r["data"]["net_positions"]
        assert "VARIAS" not in r["data"]["by_ticker"]

    def test_cash_row_is_ignored(self, seed_net_positions):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        # RECIBO DE COBRO has no ticker, so it would not contribute anyway;
        # verify the total is not inflated by the $600k cash row or the $350k VARIAS row.
        assert r["data"]["total"] == pytest.approx(100000 + 200000 + 1330, 0.01)

    def test_total_is_not_sum_of_absolutes(self, seed_net_positions):
        r = calculate_portfolio_allocation(user_id="demo")
        assert r["ok"] is True
        # Sum of absolute historical montos would be much larger; net total is smaller.
        historical_abs = 5000 + 5200 + 2250 + 920 + 350000 + 600000 + 100000 + 200000
        assert r["data"]["total"] < historical_abs

    def test_concentration_uses_net_positions(self, seed_net_positions):
        r = analyze_concentration(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["top_5"][0]["ticker"] == "YPFD"
        # META has net 0, so it should not appear in the ranked list
        assert all(item["ticker"] != "META" for item in r["data"]["top_5"])

    def test_get_portfolio_exposes_net_positions(self, seed_net_positions):
        r = get_portfolio(user_id="demo")
        assert r["ok"] is True
        assert "net_positions" in r["data"]
        assert r["data"]["net_positions"].get("SPY") == -1330
        assert "META" not in r["data"]["net_positions"]
        assert "VARIAS" not in r["data"]["net_positions"]


# ═══════════════════════════════════════════════════════════════════════════
# Alerts
# ═══════════════════════════════════════════════════════════════════════════


class TestAlerts:
    def test_create_alert_succeeds(self, temp_db):
        r = create_alert("SPY", ">", 500.0, user_id="demo")
        assert r["ok"] is True
        assert r["data"]["alert_id"] is not None
        assert r["data"]["status"] == "active"
        assert r["data"]["ticker"] == "SPY"

    def test_create_alert_rejects_bad_condition(self):
        r = create_alert("SPY", "=", 500.0, user_id="demo")
        assert r["ok"] is False

    def test_create_alert_rejects_negative_target(self):
        r = create_alert("SPY", ">", -1.0, user_id="demo")
        assert r["ok"] is False

    def test_alert_persisted_in_db(self, temp_db):
        create_alert("SPY", ">", 500.0, user_id="demo")
        import sqlite3

        conn = sqlite3.connect(temp_db)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM alerts WHERE ticker = 'SPY'").fetchone()
        conn.close()
        assert row is not None
        assert row["condition"] == ">"
        assert float(row["target"]) == 500.0
        assert row["status"] == "active"

    def test_evaluate_alerts_empty_returns_message(self, temp_db):
        from adaptadores_mcp.tools.alerts import evaluate_alerts

        r = evaluate_alerts(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["evaluated"] == 0
        assert "alertas activas" in r["data"]["message"].lower()

    def test_evaluate_alerts_triggers_when_price_above_target(self, temp_db):
        """When current price > target with '>' condition, alert triggers."""
        create_alert("SPY", ">", 500.0, user_id="demo")

        from adaptadores_mcp.tools.alerts import evaluate_alerts

        with patch("adaptadores_mcp.tools.quotes.get_quote") as mock_quote:
            mock_quote.return_value = {
                "ok": True, "data": {"price": 505.0, "currency": "USD"}, "error": None, "meta": {},
            }
            r = evaluate_alerts(user_id="demo")
            assert r["ok"] is True
            assert r["data"]["evaluated"] == 1
            assert len(r["data"]["triggered"]) == 1
            assert r["data"]["triggered"][0]["status"] == "triggered"
            assert r["data"]["triggered"][0]["current_price"] == 505.0

    def test_evaluate_alerts_does_not_trigger_below_target(self, temp_db):
        """When current price < target with '>' condition, alert stays active."""
        create_alert("SPY", ">", 500.0, user_id="demo")

        from adaptadores_mcp.tools.alerts import evaluate_alerts

        with patch("adaptadores_mcp.tools.quotes.get_quote") as mock_quote:
            mock_quote.return_value = {
                "ok": True, "data": {"price": 495.0, "currency": "USD"}, "error": None, "meta": {},
            }
            r = evaluate_alerts(user_id="demo")
            assert r["ok"] is True
            assert r["data"]["evaluated"] == 1
            assert len(r["data"]["triggered"]) == 0
            assert len(r["data"]["active"]) == 1

    def test_evaluate_alerts_works_via_call_tool(self, temp_db):
        """Verify evaluate_alerts is reachable through call_tool dispatch."""
        create_alert("SPY", ">", 500.0, user_id="demo")

        with patch("adaptadores_mcp.tools.quotes.get_quote") as mock_quote:
            mock_quote.return_value = {
                "ok": True, "data": {"price": 505.0, "currency": "USD"}, "error": None, "meta": {},
            }
            r = call_tool("evaluate_alerts", {"user_id": "demo"})
            assert r["ok"] is True
            assert r["data"]["evaluated"] == 1
            assert len(r["data"]["triggered"]) == 1


# ═══════════════════════════════════════════════════════════════════════════
# Thesis
# ═══════════════════════════════════════════════════════════════════════════


class TestThesis:
    def test_create_thesis_succeeds(self, temp_db):
        r = create_thesis("META", "bullish", 600.0, "Strong fundamentals", user_id="demo")
        assert r["ok"] is True
        assert r["data"]["thesis_id"] is not None
        assert r["data"]["status"] == "open"

    def test_list_theses_returns_created(self, temp_db):
        create_thesis("META", "bullish", 600.0, "test", user_id="demo")
        r = list_theses(user_id="demo")
        assert r["ok"] is True
        assert r["data"]["count"] == 1
        assert r["data"]["theses"][0]["ticker"] == "META"

    def test_close_thesis_bullish_correct(self, temp_db):
        create_thesis("META", "bullish", 600.0, "test", user_id="demo")
        r = close_thesis(thesis_id=1, actual_price=650.0, user_id="demo")
        assert r["ok"] is True
        assert r["data"]["prediction_correct"] is True
        assert r["data"]["difference"] == 50.0

    def test_close_thesis_bearish_incorrect(self, temp_db):
        create_thesis("META", "bearish", 600.0, "test", user_id="demo")
        r = close_thesis(thesis_id=1, actual_price=650.0, user_id="demo")
        assert r["ok"] is True
        assert r["data"]["prediction_correct"] is False

    def test_close_nonexistent_thesis(self, temp_db):
        r = close_thesis(thesis_id=999, actual_price=100.0, user_id="demo")
        assert r["ok"] is False
        assert "not found" in r["error"].lower()

    def test_list_theses_filtered_by_status(self, temp_db):
        create_thesis("META", "bullish", 600.0, "test", user_id="demo")
        create_thesis("SPY", "bearish", 400.0, "test", user_id="demo")
        close_thesis(thesis_id=1, actual_price=650.0, user_id="demo")
        r_open = list_theses(user_id="demo", status="open")
        assert r_open["data"]["count"] == 1
        r_closed = list_theses(user_id="demo", status="closed")
        assert r_closed["data"]["count"] == 1


# ═══════════════════════════════════════════════════════════════════════════
# Comparison
# ═══════════════════════════════════════════════════════════════════════════


class TestComparison:
    def test_compare_instruments_mocked(self, temp_db):
        """Verify comparison returns side-by-side data."""
        info = {
            "regularMarketPrice": 100.0,
            "currency": "USD",
            "marketCap": 500_000_000_000,
            "sector": "Technology",
            "trailingPE": 25.0,
            "fiftyTwoWeekHigh": 120.0,
            "fiftyTwoWeekLow": 80.0,
            "shortName": "Test Corp",
        }

        with patch("adaptadores_mcp.tools.comparison.yf.Ticker") as mock_ticker:
            mock_tk = MagicMock()
            mock_tk.info = info
            mock_ticker.return_value = mock_tk

            r = compare_instruments("AAPL", "MSFT", user_id="demo")
            assert r["ok"] is True
            assert "AAPL" in r["data"]
            assert "MSFT" in r["data"]
            assert r["data"]["AAPL"]["price"] == 100.0

    def test_compare_sanitises_tickers(self, temp_db):
        with patch("adaptadores_mcp.tools.comparison.yf.Ticker") as mock_ticker:
            mock_tk = MagicMock()
            mock_tk.info = {"regularMarketPrice": 100}
            mock_ticker.return_value = mock_tk
            r = compare_instruments("  aapl ", " msft ", user_id="demo")
            assert r["ok"] is True
            assert "AAPL" in r["data"]
            assert "MSFT" in r["data"]

    def test_compare_rejects_empty_ticker(self):
        r = compare_instruments("", "MSFT", user_id="demo")
        assert r["ok"] is False
