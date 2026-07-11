"""Portfolio analysis — upload, parsing, allocation, and concentration.

Public API:
    parse_file       — Detect format and yield ParsedRow items.
    validate_columns  — Check that required Excel/CSV columns are present.
    insert_operaciones — Bulk insert parsed rows into SQLite.
    classify_asset    — Map a ticker to its asset class.
    FileTooLargeError, UnsupportedFormatError, MissingColumnsError
"""

from portfolio.parser import (
    FileTooLargeError,
    ParsedRow,
    UnsupportedFormatError,
    insert_operaciones,
    parse_file,
)
from portfolio.validator import MissingColumnsError, validate_columns

__all__ = [
    "parse_file",
    "validate_columns",
    "insert_operaciones",
    "classify_asset",
    "ParsedRow",
    "FileTooLargeError",
    "UnsupportedFormatError",
    "MissingColumnsError",
]
