"""Quote tool — cached U.S. underlying prices via yfinance.

Every call checks the SQLite price_cache first (TTL-based).
On cache miss it fetches live data from yfinance and stores the result.
"""

from __future__ import annotations

import datetime as dt
import logging

import yfinance as yf

from adaptadores_mcp.security import sanitise_ticker, validate_user_id

logger = logging.getLogger(__name__)

# ── helpers ────────────────────────────────────────────────────────────────


def _cache_key(ticker: str) -> str:
    return f"price_cache:{ticker.upper()}"


def _read_cache(conn, ticker: str, ttl_seconds: int = 300) -> dict | None:
    """Return cached quote if fresh, otherwise None."""
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    row = conn.execute(
        """SELECT price, currency, last_update, ttl_seconds
           FROM price_cache WHERE ticker = ?""",
        (ticker.upper(),),
    ).fetchone()
    if row is None:
        return None
    if row["last_update"] is None:
        return None
    try:
        last = dt.datetime.fromisoformat(row["last_update"])
        age = (dt.datetime.now(dt.timezone.utc) - last).total_seconds()
        effective_ttl = row["ttl_seconds"] if row["ttl_seconds"] else ttl_seconds
        if age < effective_ttl:
            return {
                "price": float(row["price"]),
                "currency": row["currency"],
                "last_update": row["last_update"],
                "source": "cache",
            }
    except (ValueError, TypeError):
        pass
    return None


def _write_cache(conn, ticker: str, price: float, currency: str, ttl: int) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    conn.execute(
        """INSERT OR REPLACE INTO price_cache (ticker, price, currency, last_update, ttl_seconds)
           VALUES (?, ?, ?, ?, ?)""",
        (ticker.upper(), price, currency, now, ttl),
    )
    conn.commit()


# ── public tool ─────────────────────────────────────────────────────────────


def get_quote(ticker: str, user_id: str) -> dict:
    """Return latest price for *ticker* (U.S. underlying).

    Returns:
        {"ok": True,  "data": {price, currency, last_update}, "error": None, "meta": ...}
        {"ok": False, "data": None, "error": "<message>",      "meta": ...}
    """
    try:
        ticker = sanitise_ticker(ticker)
        validate_user_id(user_id)
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    from api.db import get_connection

    try:
        with get_connection() as conn:
            # 1. Try cache
            cached = _read_cache(conn, ticker)
            if cached is not None:
                return {"ok": True, "data": cached, "error": None, "meta": {"source": "cache"}}

            # 2. Fetch from yfinance
            logger.info("Cache miss for %s — fetching from yfinance", ticker)
            tk = yf.Ticker(ticker)
            info = tk.info or {}
            price = info.get("regularMarketPrice") or info.get("currentPrice") or info.get("previousClose")
            currency = info.get("currency", "USD")

            if price is None:
                return {
                    "ok": False,
                    "data": None,
                    "error": f"No price data returned for {ticker}",
                    "meta": {"ticker": ticker},
                }

            _write_cache(conn, ticker, float(price), str(currency), ttl=300)

        return {
            "ok": True,
            "data": {
                "price": float(price),
                "currency": str(currency),
                "last_update": dt.datetime.now(dt.timezone.utc).isoformat(),
                "source": "yfinance",
            },
            "error": None,
            "meta": {"ticker": ticker, "source": "yfinance"},
        }
    except Exception as exc:
        logger.exception("get_quote failed for %s", ticker)
        return {"ok": False, "data": None, "error": str(exc), "meta": {"ticker": ticker}}
