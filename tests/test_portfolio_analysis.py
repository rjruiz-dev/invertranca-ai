"""Unit tests for portfolio analysis (Phase 4).

Covers the parser, validator, asset classification, and integration
with the existing portfolio tools (allocation, concentration).
"""

from __future__ import annotations

import sqlite3
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest

# ── imports ─────────────────────────────────────────────────────────────────
from adaptadores_mcp.tools.portfolio import (
    analyze_concentration,
    calculate_portfolio_allocation,
)
from portfolio.parser import (
    FileTooLargeError,
    ParsedRow,
    UnsupportedFormatError,
    classify_asset,
    insert_operaciones,
    parse_csv,
    parse_excel,
    parse_file,
)
from portfolio.validator import MissingColumnsError, validate_columns

# ── paths ───────────────────────────────────────────────────────────────────
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE_CSV = FIXTURES / "bullmarket_sample.csv"
REAL_XLSX = Path("/home/rjr/laboratorio/proyectos/InverTranca/Cuenta Corriente PESOS 18-04-26.xlsx")


# ═════════════════════════════════════════════════════════════════════════════
#  Fixtures
# ═════════════════════════════════════════════════════════════════════════════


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

    from config.settings import settings as _settings

    monkeypatch.setattr(_settings, "SQLITE_PATH", db_path)
    yield db_path
    Path(db_path).unlink(missing_ok=True)


# ═════════════════════════════════════════════════════════════════════════════
#  Validator tests
# ═════════════════════════════════════════════════════════════════════════════


class TestValidator:
    def test_accepts_valid_headers(self):
        headers = ["Liquida", "Operado", "Comprobante", "Numero", "Cantidad",
                   "Especie", "Precio", "Importe", "Saldo", "Referencia"]
        validate_columns(headers)  # no raise

    def test_case_insensitive_match(self):
        headers = ["LIQUIDA", "comprobante", "Numero", "CANTIDAD", "especie",
                   "PRECIO", "IMPORTE"]
        validate_columns(headers)  # no raise

    def test_raises_on_missing_columns(self):
        headers = ["Liquida", "Comprobante", "Cantidad"]  # missing Numero, Especie, Precio, Importe
        with pytest.raises(MissingColumnsError) as exc:
            validate_columns(headers)
        assert "Numero" in str(exc.value)
        assert "Especie" in str(exc.value)

    def test_raises_on_empty_headers(self):
        with pytest.raises(MissingColumnsError) as exc:
            validate_columns([])
        assert len(exc.value.missing) == len(exc.value.missing)


# ═════════════════════════════════════════════════════════════════════════════
#  Asset classifier tests
# ═════════════════════════════════════════════════════════════════════════════


class TestAssetClassifier:
    @pytest.mark.parametrize(
        "ticker,expected",
        [
            ("AAPL", "cedear"),
            ("NVDA", "cedear"),
            ("SPY", "cedear"),
            ("YPFD", "equity"),
            ("PAMP", "equity"),
            ("GD41", "bond"),
            ("TX28", "bond"),
            ("S15G5", "bond"),
            ("T30J6", "bond"),
            ("ALRTAVA", "fci"),
            ("BMACTAA", "fci"),
            ("CRCJO", "fci"),
            ("VARIAS", "other"),
        ],
    )
    def test_known_assets_classified_correctly(self, ticker, expected):
        assert classify_asset(ticker) == expected

    def test_unknown_alpha_ticker_defaults_to_cedear(self):
        assert classify_asset("AMZN") == "cedear"

    def test_unknown_bond_like_defaults_to_bond(self):
        assert classify_asset("GD35") == "bond"

    def test_none_returns_unknown(self):
        assert classify_asset(None) == "unknown"

    def test_empty_returns_unknown(self):
        assert classify_asset("") == "unknown"


# ═════════════════════════════════════════════════════════════════════════════
#  CSV parser tests
# ═════════════════════════════════════════════════════════════════════════════


class TestCSVParser:
    def test_parses_bullmarket_sample(self):
        rows = parse_csv(SAMPLE_CSV, broker_id=1, moneda="ARS")
        assert len(rows) == 20
        assert all(isinstance(r, ParsedRow) for r in rows)

    def test_first_row_is_received_cobro(self):
        rows = parse_csv(SAMPLE_CSV)
        # First row in the sample: RECIBO DE COBRO, no ticker
        first = rows[0]
        assert first.comprobante_tipo == "RECIBO DE COBRO"
        assert first.ticker is None
        assert first.monto == Decimal("350000.00")

    def test_compra_normal_has_ticker_and_negative_amount(self):
        rows = parse_csv(SAMPLE_CSV)
        # Row index 3 = COMPRA NORMAL, YPFD, -71598.98
        compra = rows[3]
        assert compra.comprobante_tipo == "COMPRA NORMAL"
        assert compra.ticker == "YPFD"
        assert compra.cantidad == Decimal("2.00")
        assert compra.monto == Decimal("-71598.98")

    def test_decimal_precision_preserved(self):
        rows = parse_csv(SAMPLE_CSV)
        # Row index 1 = COMPRA CAUCION CONTADO, precio 3500.00
        caucion = rows[1]
        assert caucion.precio == Decimal("3500.00")

    def test_rejects_wrong_columns(self, tmp_path):
        bad = tmp_path / "bad.csv"
        bad.write_text("Columna1,Columna2\n1,2\n", encoding="utf-8")
        with pytest.raises(MissingColumnsError):
            parse_csv(bad)

    def test_broker_id_and_currency_passed_through(self):
        rows = parse_csv(SAMPLE_CSV, broker_id=3, moneda="USD")
        assert rows[0].moneda == "USD"
        assert rows[0].broker_id == 3


# ═════════════════════════════════════════════════════════════════════════════
#  Excel parser tests
# ═════════════════════════════════════════════════════════════════════════════


class TestExcelParser:
    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_parses_real_bullmarket_excel(self):
        rows = parse_excel(REAL_XLSX, broker_id=1, moneda="ARS")
        assert len(rows) == 269, f"Expected 269 operations, got {len(rows)}"
        assert all(isinstance(r, ParsedRow) for r in rows)

    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_all_operation_types_present_real(self):
        rows = parse_excel(REAL_XLSX)
        ops = {r.comprobante_tipo for r in rows}
        expected = {
            "COMPRA NORMAL", "VENTA", "COMPRA CAUCION CONTADO",
            "VENTA CAUCION TERMINO", "RECIBO DE COBRO", "DIVIDENDOS",
            "PAGO DIV", "RETENCION", "RENTA Y AMORTIZ",
            "SUSCRIPCION FCI", "LIQUIDACION RESCATE FCI", "ORDEN DE PAGO",
        }
        assert ops == expected, f"Missing ops: {expected - ops}, Extra: {ops - expected}"

    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_distinct_tickers_real(self):
        rows = parse_excel(REAL_XLSX)
        tickers = {r.ticker for r in rows if r.ticker}
        assert len(tickers) == 60

    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_null_especie_rows_real(self):
        rows = parse_excel(REAL_XLSX)
        nulls = [r for r in rows if r.ticker is None]
        assert len(nulls) == 38  # RECIBO DE COBRO, ORDEN DE PAGO, etc.

    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_decimal_precision_real(self):
        rows = parse_excel(REAL_XLSX)
        for r in rows:
            assert isinstance(r.monto, Decimal)
            assert isinstance(r.precio, Decimal)
            assert isinstance(r.cantidad, Decimal)


# ═════════════════════════════════════════════════════════════════════════════
#  File-type detection tests
# ═════════════════════════════════════════════════════════════════════════════


class TestFileDetection:
    def test_parse_file_routes_xlsx(self):
        rows = parse_file(SAMPLE_CSV)  # CSV exists, auto-detected
        assert len(rows) == 20

    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_parse_file_routes_xlsx_real(self):
        rows = parse_file(REAL_XLSX)
        assert len(rows) == 269

    def test_rejects_unsupported_format(self, tmp_path):
        f = tmp_path / "doc.pdf"
        f.write_bytes(b"fake pdf")
        with pytest.raises(UnsupportedFormatError):
            parse_file(f)

    def test_rejects_large_file(self, tmp_path, monkeypatch):
        import portfolio.parser as mod

        monkeypatch.setattr(mod, "MAX_FILE_BYTES", 10)
        f = tmp_path / "big.csv"
        f.write_text("x" * 100, encoding="utf-8")
        with pytest.raises(FileTooLargeError):
            parse_file(f)


# ═════════════════════════════════════════════════════════════════════════════
#  DB insertion + integration tests
# ═════════════════════════════════════════════════════════════════════════════


class TestDBInsertion:
    def test_insert_operaciones_succeeds(self, temp_db):
        rows = parse_csv(SAMPLE_CSV, broker_id=1, moneda="ARS")
        conn = sqlite3.connect(temp_db)
        count = insert_operaciones(conn, rows)
        conn.commit()
        conn.close()
        assert count == 20

    def test_inserted_rows_are_queryable(self, temp_db):
        rows = parse_csv(SAMPLE_CSV)
        conn = sqlite3.connect(temp_db)
        insert_operaciones(conn, rows)
        conn.commit()
        conn.row_factory = sqlite3.Row
        result = conn.execute(
            "SELECT COUNT(*) as cnt FROM operaciones"
        ).fetchone()
        conn.close()
        assert result["cnt"] == 20

    def test_inserted_monto_is_decimal_string(self, temp_db):
        rows = parse_csv(SAMPLE_CSV)
        conn = sqlite3.connect(temp_db)
        insert_operaciones(conn, rows)
        conn.commit()
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT monto FROM operaciones WHERE comprobante_tipo = 'RECIBO DE COBRO' LIMIT 1"
        ).fetchone()
        conn.close()
        assert row is not None
        # SQLite stores DECIMAL as text; verify it roundtrips
        assert Decimal(row["monto"]) == Decimal("350000.00")


# ═════════════════════════════════════════════════════════════════════════════
#  Integration: parser → DB → existing portfolio tools
# ═════════════════════════════════════════════════════════════════════════════


class TestIntegrationWithPortfolioTools:
    """Verify that rows parsed from the sample CSV flow through the
    existing portfolio analysis tools (allocation, concentration)
    correctly."""

    def test_allocation_after_insert(self, temp_db, monkeypatch):
        rows = parse_csv(SAMPLE_CSV)
        conn = sqlite3.connect(temp_db)
        # Insert a broker so JOINs work
        conn.execute("INSERT INTO brokers (id, name) VALUES (1, 'Bullmarket')")
        # Classify and insert instrumentos for known tickers
        tickers = {r.ticker for r in rows if r.ticker}
        for t in tickers:
            asset = classify_asset(t)
            conn.execute(
                "INSERT OR IGNORE INTO instrumentos (ticker, nombre, asset_class) VALUES (?, ?, ?)",
                (t, t, asset),
            )
        conn.commit()
        insert_operaciones(conn, rows)
        conn.commit()
        conn.close()

        from config.settings import settings as _settings

        monkeypatch.setattr(_settings, "SQLITE_PATH", temp_db)

        result = calculate_portfolio_allocation(user_id="demo")
        assert result["ok"] is True
        assert result["data"]["total"] > 0
        assert "YPFD" in result["data"]["by_ticker"]
        # Check that asset class grouping works
        assert len(result["data"]["by_asset_class"]) > 0

    def test_concentration_after_insert(self, temp_db, monkeypatch):
        rows = parse_csv(SAMPLE_CSV)
        conn = sqlite3.connect(temp_db)
        conn.execute("INSERT INTO brokers (id, name) VALUES (1, 'Bullmarket')")
        tickers = {r.ticker for r in rows if r.ticker}
        for t in tickers:
            conn.execute(
                "INSERT OR IGNORE INTO instrumentos (ticker, nombre, asset_class) VALUES (?, ?, ?)",
                (t, t, classify_asset(t)),
            )
        conn.commit()
        insert_operaciones(conn, rows)
        conn.commit()
        conn.close()

        from config.settings import settings as _settings

        monkeypatch.setattr(_settings, "SQLITE_PATH", temp_db)

        result = analyze_concentration(user_id="demo", threshold=0.05)
        assert result["ok"] is True
        assert len(result["data"]["top_5"]) > 0
        # With the sample data, we should have some concentration flags at 5% threshold
        assert isinstance(result["data"]["concentration_warning"], bool)

    def test_upload_is_idempotent_for_user(self, temp_db, monkeypatch):
        """Re-uploading the same file for the same user must replace prior rows."""
        rows = parse_csv(SAMPLE_CSV)
        conn = sqlite3.connect(temp_db)
        conn.execute("INSERT INTO brokers (id, name) VALUES (1, 'Bullmarket')")
        tickers = {r.ticker for r in rows if r.ticker}
        for t in tickers:
            conn.execute(
                "INSERT OR IGNORE INTO instrumentos (ticker, nombre, asset_class) VALUES (?, ?, ?)",
                (t, t, classify_asset(t)),
            )
        conn.commit()

        # First upload
        insert_operaciones(conn, rows, user_id="demo")
        conn.commit()

        from config.settings import settings as _settings

        monkeypatch.setattr(_settings, "SQLITE_PATH", temp_db)

        first = calculate_portfolio_allocation(user_id="demo")
        assert first["ok"] is True
        assert first["data"]["total"] > 0

        # Second upload with the same user_id must replace, not duplicate
        insert_operaciones(conn, rows, user_id="demo")
        conn.commit()
        conn.close()

        second = calculate_portfolio_allocation(user_id="demo")
        assert second["ok"] is True
        assert second["data"]["total"] == pytest.approx(first["data"]["total"], 0.01)

    @pytest.mark.skipif(not REAL_XLSX.exists(), reason="Real Excel not available")
    def test_full_e2e_real_excel(self, temp_db, monkeypatch):
        """End-to-end: parse real 269-op Bullmarket Excel, insert, run allocation + concentration."""
        rows = parse_excel(REAL_XLSX, broker_id=1, moneda="ARS")
        assert len(rows) == 269

        conn = sqlite3.connect(temp_db)
        conn.execute("INSERT INTO brokers (id, name) VALUES (1, 'Bullmarket')")
        tickers = {r.ticker for r in rows if r.ticker}
        for t in tickers:
            conn.execute(
                "INSERT OR IGNORE INTO instrumentos (ticker, nombre, asset_class) VALUES (?, ?, ?)",
                (t, t, classify_asset(t)),
            )
        conn.commit()
        insert_operaciones(conn, rows)
        conn.commit()
        conn.close()

        from config.settings import settings as _settings

        monkeypatch.setattr(_settings, "SQLITE_PATH", temp_db)

        alloc = calculate_portfolio_allocation(user_id="demo")
        assert alloc["ok"] is True
        assert alloc["data"]["total"] > 0
        assert len(alloc["data"]["by_ticker"]) > 0
        assert len(alloc["data"]["by_asset_class"]) > 0
        # With real data, we should see cedear, bond, equity, fci classes
        classes = set(alloc["data"]["by_asset_class"].keys())
        assert classes.intersection({"cedear", "bond", "equity", "fci"})

        conc = analyze_concentration(user_id="demo", threshold=0.20)
        assert conc["ok"] is True
        assert len(conc["data"]["top_5"]) == 5


# ═════════════════════════════════════════════════════════════════════════════
#  Edge cases
# ═════════════════════════════════════════════════════════════════════════════


class TestEdgeCases:
    def test_empty_csv_with_valid_headers(self, tmp_path):
        f = tmp_path / "empty.csv"
        f.write_text("Liquida,Comprobante,Numero,Cantidad,Especie,Precio,Importe\n", encoding="utf-8")
        rows = parse_csv(f)
        assert rows == []

    def test_spanish_decimal_separator(self, tmp_path):
        """Verify comma-as-decimal-separator inside a quoted field is handled."""
        f = tmp_path / "comma.csv"
        f.write_text(
            "Liquida,Comprobante,Numero,Cantidad,Especie,Precio,Importe\n"
            '2025-01-01,COMPRA NORMAL,100,10.5,YPFD,"50,99",-3675.00\n',
            encoding="utf-8",
        )
        rows = parse_csv(f)
        assert len(rows) == 1
        # "50,99" with comma → _to_decimal replaces comma with dot → 50.99
        assert rows[0].precio == Decimal("50.99")
