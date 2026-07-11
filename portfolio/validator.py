"""Schema validation for portfolio uploads.

Checks that uploaded Excel/CSV files contain the columns expected by
the Bullmarket format parser before any row processing begins.
"""

from __future__ import annotations

from typing import Any


class MissingColumnsError(ValueError):
    """Raised when one or more required columns are absent from the file.

    Attributes:
        missing: list of column names that were required but not found.
        found:   list of column names actually present in the file.
    """

    def __init__(self, missing: list[str], found: list[str]) -> None:
        self.missing = missing
        self.found = found
        msg = (
            f"Faltan las siguientes columnas requeridas: {', '.join(missing)}. "
            f"Columnas encontradas: {', '.join(found) if found else '(ninguna)'}"
        )
        super().__init__(msg)


# Canonical set of required Bullmarket columns (case-insensitive match).
REQUIRED_COLUMNS: list[str] = [
    "Liquida",
    "Comprobante",
    "Numero",
    "Cantidad",
    "Especie",
    "Precio",
    "Importe",
]


# Additional columns that are accepted but not required.
OPTIONAL_COLUMNS: list[str] = [
    "Operado",
    "Saldo",
    "Referencia",
]


def validate_columns(headers: list[Any]) -> None:
    """Raise MissingColumnsError if any required column is absent.

    Matching is case-insensitive — "LIQUIDA", "liquida", and "Liquida"
    are all accepted. Extra columns are fine; only missing REQUIRED
    columns cause an error.

    Args:
        headers: The first row of the file (column names).

    Raises:
        MissingColumnsError: when one or more required columns are missing.
    """
    normalized = [str(h).strip() if h is not None else "" for h in headers]
    found_set = set(h.lower() for h in normalized if h)
    required_set = set(c.lower() for c in REQUIRED_COLUMNS)
    missing = [c for c in REQUIRED_COLUMNS if c.lower() not in found_set]
    if missing:
        raise MissingColumnsError(missing, normalized)
