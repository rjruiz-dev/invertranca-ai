"""Excel/CSV portfolio parser for Bullmarket format.

Parses "Cuenta Corriente PESOS" (and similar) exports into a list of
strongly-typed *ParsedRow* objects that can be bulk-inserted into the
`operaciones` table via `api.db.get_connection()`.

Column mapping (Bullmarket → SQLite):

    Excel header      DB column
    ────────────────  ─────────────────
    Liquida           fecha_liquidacion
    Comprobante       comprobante_tipo
    Numero            numero_comprobante
    Cantidad          cantidad
    Especie           ticker
    Precio            precio
    Importe           monto

The ``Operado``, ``Saldo``, and ``Referencia`` columns are present in
Bullmarket exports but are not stored in the MVP schema.
"""

from __future__ import annotations

import csv
import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, NamedTuple

from portfolio.validator import REQUIRED_COLUMNS, validate_columns

logger = logging.getLogger(__name__)

# ── file-size guard ─────────────────────────────────────────────────────────
MAX_FILE_SIZE_MB = 10
MAX_FILE_BYTES = MAX_FILE_SIZE_MB * 1_024 * 1_024

# ── column-index names (canonical, case-normalised) ─────────────────────────
COL_LIQUIDA = "liquida"
COL_COMPROBANTE = "comprobante"
COL_NUMERO = "numero"
COL_CANTIDAD = "cantidad"
COL_ESPECIE = "especie"
COL_PRECIO = "precio"
COL_IMPORTE = "importe"


# ═════════════════════════════════════════════════════════════════════════════
#  Public types
# ═════════════════════════════════════════════════════════════════════════════


class ParsedRow(NamedTuple):
    """A single validated portfolio row ready for SQLite insertion.

    All monetary fields use ``Decimal`` for lossless precision.
    ``ticker`` may be *None* for non-instrument rows (e.g. RECIBO DE COBRO).
    """

    broker_id: int
    fecha_liquidacion: str
    comprobante_tipo: str
    numero_comprobante: str
    ticker: str | None
    cantidad: Decimal
    precio: Decimal
    monto: Decimal
    moneda: str


class FileTooLargeError(ValueError):
    """Raised when an uploaded file exceeds the size limit."""


class UnsupportedFormatError(ValueError):
    """Raised when the file extension is neither .xlsx nor .csv."""


# ═════════════════════════════════════════════════════════════════════════════
#  Asset-class classifier
# ═════════════════════════════════════════════════════════════════════════════

# Known tickers observed in the Bullmarket "Cuenta Corriente PESOS" export
# plus common Argentine instruments.  Each value is the asset_class tag
# persisted in the ``instrumentos`` table.

_KNOWN_ASSETS: dict[str, str] = {
    # ── CEDEARs (foreign shares/ETFs trading on BYMA in ARS) ─────────────────
    "AAPL": "cedear", "ADBE": "cedear", "ARKK": "cedear", "BHIP": "cedear",
    "CRM": "cedear", "EDN": "cedear", "EWZ": "cedear", "GOOGL": "cedear",
    "IBIT": "cedear", "ILF": "cedear", "JNJ": "cedear", "JPM": "cedear",
    "KO": "cedear", "MELI": "cedear", "MSFT": "cedear", "NFLX": "cedear",
    "NKE": "cedear", "NU": "cedear", "NVDA": "cedear", "PFE": "cedear",
    "PG": "cedear", "PLTR": "cedear", "RBLX": "cedear", "SATL": "cedear",
    "SPY": "cedear", "T": "cedear", "V": "cedear", "VIST": "cedear",
    "WMT": "cedear", "XLV": "cedear", "XLY": "cedear", "XP": "cedear",
    # ── Argentine equities ─────────────────────────────────────────────────
    "YPFD": "equity", "PAMP": "equity", "CEPU": "equity", "SUPV": "equity",
    "GCDI": "equity",
    # ── Sovereign / provincial bonds (GD, TX, S, T, MR, MOLI, RU families) ─
    "GD41": "bond", "S12S5": "bond", "S15G5": "bond", "S17A6": "bond",
    "S27F6": "bond", "S29G5": "bond", "S30S5": "bond",
    "T13F6": "bond", "T17O5": "bond", "T30J6": "bond",
    "TX25": "bond", "TX28": "bond", "TXAR": "bond", "TZXD5": "bond",
    "MR39O": "bond", "MOLI": "bond", "RUCAO": "bond", "RUCDO": "bond",
    # ── FCI (mutual funds / money-market) ───────────────────────────────────
    "ALRTAVA": "fci", "BAINGLA": "fci", "BMACTAA": "fci", "CRCJO": "fci",
    # ── Special — composite non-instrument placeholder used by brokers ──────
    "VARIAS": "other",
}


def classify_asset(ticker: str | None) -> str:
    """Return the asset class for *ticker*, defaulting to ``"unknown"``.

    Uses the curated ``_KNOWN_ASSETS`` map and a heuristic fallback for
    tickers not yet catalogued:
    - 3-to-4-letter US-style tickers → ``cedear`` (most likely a CEDEAR)
    - short tickers starting with digits / letters (T/GD/S) → ``bond``

    Args:
        ticker: Raw ticker string from the portfolio row; may be *None*.

    Returns:
        One of ``"cedear" | "equity" | "bond" | "fci" | "other" | "unknown"``.
    """
    if not ticker:
        return "unknown"
    t = ticker.strip().upper()
    if not t:
        return "unknown"
    if t in _KNOWN_ASSETS:
        return _KNOWN_ASSETS[t]
    # Heuristic fallback
    if len(t) <= 5 and t.isalpha() and not t[0].isdigit():
        return "cedear"  # most US/CEDEAR tickers are 1–5 pure alpha chars
    if t[0].isdigit() or any(t.startswith(p) for p in ("GD", "S", "T", "MR", "RU", "TX")):
        return "bond"
    return "other"


# ═════════════════════════════════════════════════════════════════════════════
#  Parsing engine
# ═════════════════════════════════════════════════════════════════════════════


def _to_decimal(value: Any, field_name: str) -> Decimal:
    """Convert *value* to Decimal; raise on empty / non-numeric data."""
    if value is None:
        return Decimal("0")
    raw = str(value).strip().replace(",", ".")  # Spanish locale decimal sep
    if raw in ("", "-", "."):
        return Decimal("0")
    try:
        return Decimal(raw).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Campo {field_name}: valor no numérico '{str(value)[:20]}'") from exc


def _to_date_str(value: Any) -> str:
    """Convert datetime / date to ISO string for SQLite."""
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    try:
        from datetime import date, datetime as dt

        if isinstance(value, (dt, date)):
            return value.isoformat()
    except ImportError:
        pass
    return str(value).strip()


def _to_str(value: Any) -> str:
    """Safe string conversion — None becomes empty string."""
    if value is None:
        return ""
    return str(value).strip()


def _map_row(
    row: dict[str, Any],
    broker_id: int,
    moneda: str,
) -> ParsedRow:
    """Map a single row dict to a ParsedRow, converting types."""
    especie_raw = _to_str(row.get(COL_ESPECIE))

    return ParsedRow(
        broker_id=broker_id,
        fecha_liquidacion=_to_date_str(row.get(COL_LIQUIDA)),
        comprobante_tipo=_to_str(row.get(COL_COMPROBANTE)),
        numero_comprobante=_to_str(row.get(COL_NUMERO)),
        ticker=especie_raw if especie_raw else None,
        cantidad=_to_decimal(row.get(COL_CANTIDAD), "Cantidad"),
        precio=_to_decimal(row.get(COL_PRECIO), "Precio"),
        monto=_to_decimal(row.get(COL_IMPORTE), "Importe"),
        moneda=moneda,
    )


# ═════════════════════════════════════════════════════════════════════════════
#  Public API
# ═════════════════════════════════════════════════════════════════════════════


def parse_excel(
    filepath: Path,
    broker_id: int = 1,
    moneda: str = "ARS",
    *,
    sheet_name: str | None = None,
) -> list[ParsedRow]:
    """Parse a Bullmarket ``.xlsx`` file.

    Opens the workbook, picks the first sheet (or *sheet_name*),
    validates required columns, and maps every data row.

    Args:
        filepath:   Path to the ``.xlsx`` file.
        broker_id:  Foreign key for the ``brokers`` table (default 1).
        moneda:     Currency for the sheet — ``"ARS"`` for pesos,
                    ``"USD"`` for dollar accounts.
        sheet_name: Target sheet; defaults to the first sheet.

    Returns:
        List of ``ParsedRow`` ready for DB insertion.
    """
    import openpyxl

    wb = openpyxl.load_workbook(filepath, data_only=True)
    ws = wb[sheet_name] if sheet_name else wb[wb.sheetnames[0]]

    # Read headers from the first row
    rows_iter = ws.iter_rows(min_row=1, values_only=True)
    headers = [cell for cell in next(rows_iter)]
    validate_columns(headers)

    # Normalise header names for case-insensitive lookup
    header_map = {str(h).strip().lower(): idx for idx, h in enumerate(headers) if h}

    results: list[ParsedRow] = []
    for data in rows_iter:
        row_dict = {col: data[header_map[col]] for col in header_map}
        try:
            results.append(_map_row(row_dict, broker_id, moneda))
        except ValueError as exc:
            logger.warning("Saltando fila inválida: %s", exc)

    wb.close()
    return results


def parse_csv(
    filepath: Path,
    broker_id: int = 1,
    moneda: str = "ARS",
) -> list[ParsedRow]:
    """Parse a ``.csv`` portfolio export.

    Uses ``csv.DictReader`` with UTF-8-SIG encoding to handle BOM
    characters that Excel often injects.

    Normalises all header keys to lowercase so that the column-mapping
    constants (``COL_LIQUIDA``, ``COL_COMPROBANTE``, …) match regardless
    of the original casing in the file.

    Args:
        filepath:  Path to the ``.csv`` file.
        broker_id: FK for ``brokers`` (default 1).
        moneda:    Currency label.

    Returns:
        List of ``ParsedRow``.
    """
    with open(filepath, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("El archivo CSV no tiene encabezados")
        validate_columns(reader.fieldnames)

        # Normalise: build a reader whose fieldnames are already lowercased
        original_names = reader.fieldnames
        lower_map = {str(n): str(n).strip().lower() for n in original_names}

        results: list[ParsedRow] = []
        for raw in reader:
            # Map each original-keyed value to its lowercase equivalent
            row_lower: dict[str, str] = {}
            for orig, val in raw.items():
                if val is None:
                    val = ""
                row_lower[lower_map.get(str(orig), str(orig).lower())] = str(val)
            try:
                results.append(_map_row(row_lower, broker_id, moneda))
            except ValueError as exc:
                logger.warning("Saltando fila inválida: %s", exc)
        return results


def parse_file(
    filepath: Path,
    broker_id: int = 1,
    moneda: str = "ARS",
) -> list[ParsedRow]:
    """Auto-detect format and return parsed rows.

    Args:
        filepath:  Path to ``.xlsx`` or ``.csv``.
        broker_id: Broker FK.
        moneda:    Currency label.

    Raises:
        FileTooLargeError:      File exceeds ``MAX_FILE_SIZE_MB``.
        UnsupportedFormatError: Extension is not ``.xlsx`` or ``.csv``.
    """
    if filepath.stat().st_size > MAX_FILE_BYTES:
        raise FileTooLargeError(
            f"El archivo supera el límite de {MAX_FILE_SIZE_MB} MB"
        )

    suffix = filepath.suffix.lower()
    if suffix == ".xlsx":
        return parse_excel(filepath, broker_id, moneda)
    if suffix == ".csv":
        return parse_csv(filepath, broker_id, moneda)

    raise UnsupportedFormatError(
        "Solo acepto archivos Excel (.xlsx) o CSV (.csv)"
    )


def insert_operaciones(
    conn,  # sqlite3.Connection — not imported at module level to avoid coupling
    rows: list[ParsedRow],
    user_id: str | None = None,
) -> int:
    """Bulk-insert *rows* into the ``operaciones`` table.

    Uses ``executemany`` for performance.  The caller must commit.

    Args:
        conn: An open ``sqlite3.Connection``.
        rows: Parsed rows from ``parse_file`` / ``parse_excel`` / ``parse_csv``.
        user_id: Optional owner identifier. When provided, any existing rows
            for the same user are replaced (deleted first) before inserting,
            making the upload idempotent for that user.

    Returns:
        Number of rows inserted.
    """
    if user_id is not None:
        conn.execute("DELETE FROM operaciones WHERE user_id = ?", (user_id,))
    conn.executemany(
        """INSERT INTO operaciones
               (user_id, broker_id, fecha_liquidacion, comprobante_tipo, numero_comprobante,
                ticker, cantidad, precio, monto, moneda)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                user_id,
                r.broker_id,
                r.fecha_liquidacion,
                r.comprobante_tipo,
                r.numero_comprobante,
                r.ticker,
                str(r.cantidad),
                str(r.precio),
                str(r.monto),
                r.moneda,
            )
            for r in rows
        ],
    )
    return len(rows)
