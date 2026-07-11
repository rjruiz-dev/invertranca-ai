"""CEDEAR-to-US-ticker mapping for scenario analysis.

Every CEDEAR listed here maps to its yfinance-underlying U.S. ticker.
Tickers not in this whitelist are rejected with a helpful message listing
the supported universe.
"""

from __future__ import annotations

# ── CEDEAR → US Underlying ───────────────────────────────────────────────
#
# Format: "CEDEAR_TICKER": ("US_TICKER", "Company Name")
# The US ticker is what yfinance consumes; the company name is used in
# error messages and scenario labels.

_CEDEAR_MAP: dict[str, tuple[str, str]] = {
    # Technology
    "META": ("META", "Meta Platforms"),
    "AAPL": ("AAPL", "Apple"),
    "AMZN": ("AMZN", "Amazon"),
    "GOOGL": ("GOOGL", "Alphabet (Google)"),
    "MSFT": ("MSFT", "Microsoft"),
    "NFLX": ("NFLX", "Netflix"),
    "NVDA": ("NVDA", "NVIDIA"),
    "TSLA": ("TSLA", "Tesla"),
    "INTC": ("INTC", "Intel"),
    "AMD": ("AMD", "AMD"),
    # Finance
    "JPM": ("JPM", "JPMorgan Chase"),
    "GS": ("GS", "Goldman Sachs"),
    "BAC": ("BAC", "Bank of America"),
    "C": ("C", "Citigroup"),
    "WFC": ("WFC", "Wells Fargo"),
    # Consumer
    "KO": ("KO", "Coca-Cola"),
    "PEP": ("PEP", "PepsiCo"),
    "MCD": ("MCD", "McDonald's"),
    "NKE": ("NKE", "Nike"),
    "SBUX": ("SBUX", "Starbucks"),
    "WMT": ("WMT", "Walmart"),
    # Energy
    "XOM": ("XOM", "Exxon Mobil"),
    "CVX": ("CVX", "Chevron"),
    # Healthcare
    "PFE": ("PFE", "Pfizer"),
    "JNJ": ("JNJ", "Johnson & Johnson"),
    # Industrial
    "BA": ("BA", "Boeing"),
    "CAT": ("CAT", "Caterpillar"),
    "GE": ("GE", "General Electric"),
    # ETFs / Index
    "SPY": ("SPY", "SPDR S&P 500 ETF"),
    "QQQ": ("QQQ", "Invesco QQQ Trust"),
    "DIA": ("DIA", "SPDR Dow Jones ETF"),
    "EEM": ("EEM", "iShares MSCI Emerging Markets"),
    "XLF": ("XLF", "Financial Select Sector SPDR"),
    # Argentine CEDEARs with non-obvious mappings
    "METC": ("META", "Meta Platforms"),  # alternative ticker for META CEDEAR
    "GGAL": ("GGAL", "Grupo Financiero Galicia"),
    "YPFD": ("YPF", "YPF"),
    "BMA": ("BMA", "Banco Macro"),
    "PAM": ("PAM", "Pampa Energía"),
    "TEO": ("TEO", "Telecom Argentina"),
}


def resolve_ticker(ticker: str) -> tuple[str, str]:
    """Map a CEDEAR ticker to its US underlying and company name.

    Args:
        ticker: The requested CEDEAR ticker (case-insensitive).

    Returns:
        A ``(us_ticker, company_name)`` tuple.

    Raises:
        ValueError: When the ticker is not in the supported universe.
    """
    upper = ticker.upper().strip()
    if upper not in _CEDEAR_MAP:
        supported = sorted(_CEDEAR_MAP.keys())
        raise ValueError(
            f"No tengo datos para {upper}. "
            f"Tickers disponibles: {', '.join(supported[:15])}... "
            f"({len(supported)} CEDEARs en total)"
        )
    return _CEDEAR_MAP[upper]


def list_supported_tickers() -> list[str]:
    """Return all supported CEDEAR ticker symbols (sorted)."""
    return sorted(_CEDEAR_MAP.keys())


def is_supported(ticker: str) -> bool:
    """Check whether a ticker is in the CEDEAR universe."""
    return ticker.upper().strip() in _CEDEAR_MAP
