"""Regenerate the `Cuenta_Corriente_Demo.xlsx` portfolio test fixture.

This script is the *source of truth* for
`tests/fixtures/Cuenta_Corriente_Demo.xlsx`. Do not hand-edit the workbook
— change the row data below and re-run this script instead.

Synthetic content disclaimer:
    Every row below is 100% invented for this fixture. Column names,
    sheet-naming pattern, and the general "Bullmarket-style" row shapes
    were confirmed against `portfolio/parser.py` / `portfolio/validator.py`
    and the pre-existing `tests/fixtures/bullmarket_sample.csv` fixture —
    but the actual dates, amounts, comprobante numbers, and running
    balances are all made up. Nothing here is copied from any real user's
    uploaded file under `data/uploads/` (gitignored, never read for this
    script beyond the already-confirmed column schema:
    Liquida, Operado, Comprobante, Numero, Cantidad, Especie, Precio,
    Importe, Saldo, Referencia).

Pipeline notes (confirmed by reading `portfolio/parser.py` /
`adaptadores_mcp/tools/portfolio.py` / `adaptadores_mcp/security.py` /
`api/main.py` before building this fixture):
    - `portfolio.parser.parse_excel(path, moneda=..., sheet_name=...)`
      parses ONE sheet at a time; `moneda` ("ARS"/"USD") is an explicit
      caller-supplied argument, NOT auto-detected from the sheet name.
      `api/main.py`'s upload endpoint currently hardcodes `moneda="ARS"`.
      The "Cuenta Corriente <MONEDA> <fecha>" sheet-name convention is
      therefore a human-readable label only, not something the current
      pipeline parses programmatically — a future demo script/UI would
      need to pass the right `moneda` per sheet explicitly.
    - `adaptadores_mcp.security.validate_user_id()` only authorises a
      single hardcoded user (`settings.DEMO_USER_ID`, default `"demo"`) —
      this is a single-user demo app, not multi-tenant.
    - `portfolio.parser.insert_operaciones(conn, rows, user_id=...)` is
      "upload-idempotent": every call **deletes all existing rows for
      that `user_id` first**, then inserts `rows`. This was verified
      empirically while building this fixture: calling it twice in a row
      for the same user (e.g. once per currency sheet) makes the *second*
      call erase the first upload's rows, leaving only the last sheet's
      data. Consequence for Phase 2 (`scripts/demo.py`, out of scope
      here): to combine sheet 1 (or 2) with sheet 3 into one "mixed
      pesos/dólares" snapshot for the demo user, concatenate the parsed
      row lists in Python **before** calling `insert_operaciones` once —
      e.g. `insert_operaciones(conn, rows_ars + rows_usd,
      user_id=settings.DEMO_USER_ID)` — rather than calling it once per
      sheet.
    - Asset classification (`classify_asset()` in `portfolio/parser.py`)
      is ticker-based via the `_KNOWN_ASSETS` dict (with a heuristic
      fallback). Every ticker used below is taken from that dict so the
      demo is recognised as the intended asset class, not "unknown":
        bonds  -> TX28, GD41, S17A6, TX25, TXAR
        cedear -> AAPL, MSFT, NVDA, GOOGL, MELI, SPY
        equity -> YPFD
        VARIAS -> special caución placeholder (net position ignored by
                  `_ticker_is_valid`, matching real caución round-trips)
      Sheet 3 (USD) deliberately avoids reusing a ticker that also
      appears in sheet 1/2: `calculate_portfolio_allocation()` picks a
      ticker's currency via `dict.setdefault()` (first row wins), so a
      shared ticker across currencies would get silently attributed to
      whichever sheet's rows happen to be inserted first — muddying the
      "mixed pesos/dólares" demonstration.
    - Cash-only rows (RECIBO DE COBRO, RETENCION, DIVIDENDOS, ...) need
      `Cantidad == 0` so `_is_cash_row()` in
      `adaptadores_mcp/tools/portfolio.py` excludes them from net
      positions, exactly like in `bullmarket_sample.csv`.

Scenario design (3 sheets in ONE workbook):
    1. "Cuenta Corriente PESOS 15-01-26" — bond-concentrated portfolio.
       ~93% of net position value sits in 3 bond tickers -> triggers
       `analyze_concentration`'s default 20% threshold on every one of
       them.
    2. "Cuenta Corriente PESOS 16-01-26" — CEDEAR-overexposed portfolio.
       ~99% of net position value sits in 5 large-cap CEDEARs.
    3. "Cuenta Corriente USD 15-01-26" — a small USD-denominated leg
       (SPY + GD41). It is NOT meant to be loaded alone: a future
       demo script should load this sheet with `moneda="USD"` *together*
       with sheet 1 or 2 (`moneda="ARS"`) under the same `user_id` to
       reproduce "operaciones mixtas en pesos y dólares"
       (`by_currency` then shows both ARS and USD).

    Fixture dates (Jan 2026) are deliberately different from the real
    protected file mentioned in the task context
    (`Cuenta Corriente PESOS 20-07-26.xlsx`, gitignored) so this synthetic
    fixture can never be confused with — or accidentally shadow — real
    user data. The currency label uses "USD" rather than "DOLARES" only
    to stay within Excel's 31-character sheet-name limit; the pipeline
    does not parse this label programmatically (see note above), so the
    choice is cosmetic.

Usage:
    python tests/fixtures/generate_cuenta_corriente_demo_xlsx.py
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl

FIXTURE_PATH = Path(__file__).resolve().parent / "Cuenta_Corriente_Demo.xlsx"

HEADERS = [
    "Liquida",
    "Operado",
    "Comprobante",
    "Numero",
    "Cantidad",
    "Especie",
    "Precio",
    "Importe",
    "Saldo",
    "Referencia",
]

Row = tuple[Any, Any, str, str, float, str, float, float, float, str]


def _running_balance(rows: list[tuple], importe_idx: int = 7) -> list[Row]:
    """Fill in the `Saldo` column as a running total of `Importe`.

    Args:
        rows: Row tuples missing the `Saldo` value, i.e.
            (Liquida, Operado, Comprobante, Numero, Cantidad, Especie,
            Precio, Importe, Referencia) — 9 elements, so `Importe` sits
            at index 7 (0-based).
        importe_idx: Index of the `Importe` field within each row tuple.

    Returns:
        Full 10-column rows with `Saldo` inserted before `Referencia`.
    """
    balance = 0.0
    full_rows: list[Row] = []
    for row in rows:
        balance += row[importe_idx]
        full_rows.append((*row[:8], round(balance, 2), row[8]))
    return full_rows


# ─────────────────────────────────────────────────────────────────────────
# Scenario 1 — "Cuenta Corriente PESOS 15-01-26": concentrated in bonds.
# Net exposure: TX28 -270000, GD41 -110000, S17A6 -60000 (bonds, ~92.6% of
# total) vs. YPFD -35000 (equity, ~7.4%) -> low diversification, every
# bond position flagged by the 20% concentration threshold.
# ─────────────────────────────────────────────────────────────────────────
SHEET_1_NAME = "Cuenta Corriente PESOS 15-01-26"
SHEET_1_ROWS = _running_balance(
    [
        (datetime(2025, 12, 1), datetime(2025, 12, 1), "RECIBO DE COBRO", "900001",
         0.0, "", 0.0, 500000.00, "CREDITO CTA. CTE."),
        (datetime(2025, 12, 2), datetime(2025, 12, 2), "COMPRA NORMAL", "900002",
         300.0, "TX28", 900.00, -270000.00, ""),
        (datetime(2025, 12, 3), datetime(2025, 12, 3), "COMPRA NORMAL", "900003",
         200.0, "GD41", 550.00, -110000.00, ""),
        (datetime(2025, 12, 4), datetime(2025, 12, 4), "COMPRA NORMAL", "900004",
         50.0, "S17A6", 1200.00, -60000.00, ""),
        (datetime(2025, 12, 5), datetime(2025, 12, 5), "COMPRA NORMAL", "900005",
         10.0, "YPFD", 3500.00, -35000.00, ""),
        (datetime(2025, 12, 8), datetime(2025, 12, 8), "COMPRA CAUCION CONTADO", "900006",
         100.0, "VARIAS", 200.00, -20000.00, ""),
        (datetime(2025, 12, 15), datetime(2025, 12, 8), "VENTA CAUCION TERMINO", "900007",
         -100.0, "VARIAS", 201.50, 20150.00, ""),
        (datetime(2025, 12, 30), datetime(2025, 12, 30), "RETENCION", "900008",
         0.0, "", 0.0, -45.30, "RET 751"),
    ]
)

# ─────────────────────────────────────────────────────────────────────────
# Scenario 2 — "Cuenta Corriente PESOS 16-01-26": overexposed to CEDEARs.
# Net exposure: AAPL -270000, MSFT -150000, NVDA -96000, GOOGL -45000,
# MELI -36000 (CEDEARs, ~99.5% of total) vs. TX25 -2800 (bond, ~0.5%).
# ─────────────────────────────────────────────────────────────────────────
SHEET_2_NAME = "Cuenta Corriente PESOS 16-01-26"
SHEET_2_ROWS = _running_balance(
    [
        (datetime(2025, 12, 1), datetime(2025, 12, 1), "RECIBO DE COBRO", "900101",
         0.0, "", 0.0, 600000.00, "CREDITO CTA. CTE."),
        (datetime(2025, 12, 2), datetime(2025, 12, 2), "COMPRA NORMAL", "900102",
         15.0, "AAPL", 18000.00, -270000.00, ""),
        (datetime(2025, 12, 3), datetime(2025, 12, 3), "COMPRA NORMAL", "900103",
         10.0, "MSFT", 15000.00, -150000.00, ""),
        (datetime(2025, 12, 4), datetime(2025, 12, 4), "COMPRA NORMAL", "900104",
         8.0, "NVDA", 12000.00, -96000.00, ""),
        (datetime(2025, 12, 5), datetime(2025, 12, 5), "COMPRA NORMAL", "900105",
         5.0, "GOOGL", 9000.00, -45000.00, ""),
        (datetime(2025, 12, 8), datetime(2025, 12, 8), "COMPRA NORMAL", "900106",
         3.0, "MELI", 12000.00, -36000.00, ""),
        (datetime(2025, 12, 10), datetime(2025, 12, 10), "COMPRA NORMAL", "900107",
         2.0, "TX25", 1400.00, -2800.00, ""),
        (datetime(2025, 12, 30), datetime(2025, 12, 30), "DIVIDENDOS", "900108",
         0.0, "AAPL", 0.0, 850.00, "AAPL BYMA"),
    ]
)

# ─────────────────────────────────────────────────────────────────────────
# Scenario 3 (USD leg) — "Cuenta Corriente USD 15-01-26": a small
# dollar-denominated account. Meant to be combined with sheet 1 or 2 under
# the same user_id (loaded with moneda="USD") to demonstrate "operaciones
# mixtas en pesos y dólares". Uses TXAR (bond) instead of GD41 so it does
# not share a ticker with sheet 1 — see the `setdefault()` currency note
# above.
# ─────────────────────────────────────────────────────────────────────────
SHEET_3_NAME = "Cuenta Corriente USD 15-01-26"
SHEET_3_ROWS = _running_balance(
    [
        (datetime(2025, 12, 1), datetime(2025, 12, 1), "RECIBO DE COBRO", "900201",
         0.0, "", 0.0, 2000.00, "TRANSFERENCIA VIA MEP"),
        (datetime(2025, 12, 5), datetime(2025, 12, 5), "COMPRA NORMAL", "900202",
         5.0, "SPY", 300.00, -1500.00, ""),
        (datetime(2025, 12, 10), datetime(2025, 12, 10), "COMPRA NORMAL", "900203",
         2.0, "TXAR", 200.00, -400.00, ""),
        (datetime(2025, 12, 30), datetime(2025, 12, 30), "RETENCION", "900204",
         0.0, "", 0.0, -5.00, "RET 751"),
    ]
)

SHEETS: list[tuple[str, list[Row]]] = [
    (SHEET_1_NAME, SHEET_1_ROWS),
    (SHEET_2_NAME, SHEET_2_ROWS),
    (SHEET_3_NAME, SHEET_3_ROWS),
]


def build_workbook() -> openpyxl.Workbook:
    """Assemble the full multi-sheet workbook in memory."""
    wb = openpyxl.Workbook()
    # Remove the default blank sheet created by openpyxl.
    wb.remove(wb.active)

    for sheet_name, rows in SHEETS:
        ws = wb.create_sheet(title=sheet_name)
        ws.append(HEADERS)
        for row in rows:
            ws.append(row)

    return wb


def main() -> None:
    wb = build_workbook()
    FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    wb.save(FIXTURE_PATH)
    print(f"Wrote {len(wb.sheetnames)} sheets to {FIXTURE_PATH}: {wb.sheetnames}")


if __name__ == "__main__":
    main()
