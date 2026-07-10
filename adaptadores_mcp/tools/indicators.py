"""Indicator tool — EMA, RSI, MACD, ATR, volume calculations via yfinance."""

from __future__ import annotations

import datetime as dt
import logging

import pandas as pd
import yfinance as yf

from adaptadores_mcp.security import sanitise_ticker, validate_user_id

logger = logging.getLogger(__name__)

# ── indicator helpers ───────────────────────────────────────────────────────


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(span=period, adjust=False).mean()
    avg_loss = loss.ewm(span=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, 1e-10)
    return 100.0 - (100.0 / (1.0 + rs))


def _macd(close: pd.Series) -> dict[str, float | None]:
    ema12 = _ema(close, 12)
    ema26 = _ema(close, 26)
    macd_line = ema12 - ema26
    signal = _ema(macd_line, 9)
    hist = macd_line - signal
    return {
        "macd_line": _last(macd_line),
        "signal_line": _last(signal),
        "histogram": _last(hist),
    }


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["High"], df["Low"], df["Close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()


def _last(series: pd.Series) -> float | None:
    """Return the last non-NaN value from a series, or None."""
    valid = series.dropna()
    if valid.empty:
        return None
    return float(valid.iloc[-1])


# ── timeframe → yfinance interval ─────────────────────────────────────────

_TIMEFRAME_MAP = {"1d": "1d", "1wk": "1wk", "1mo": "1mo"}

# ── public tool ─────────────────────────────────────────────────────────────


def calculate_indicators(ticker: str, timeframe: str = "1d", user_id: str = "") -> dict:
    """Calculate EMA 20/50/200, RSI 14, MACD, ATR, and volume for *ticker*."""
    try:
        ticker = sanitise_ticker(ticker)
        validate_user_id(user_id)
    except (ValueError, PermissionError) as exc:
        return {"ok": False, "data": None, "error": str(exc), "meta": {}}

    yf_interval = _TIMEFRAME_MAP.get(timeframe, "1d")

    try:
        tk = yf.Ticker(ticker)
        hist = tk.history(period="1y", interval=yf_interval)
        if hist.empty or "Close" not in hist.columns:
            return {
                "ok": False,
                "data": None,
                "error": f"No historical data for {ticker}",
                "meta": {"ticker": ticker},
            }

        close = hist["Close"]
        indicators = {
            "ticker": ticker,
            "timeframe": timeframe,
            "calc_date": dt.datetime.now(dt.timezone.utc).isoformat(),
            "ema_20": _last(_ema(close, 20)),
            "ema_50": _last(_ema(close, 50)),
            "ema_200": _last(_ema(close, 200)),
            "rsi_14": _last(_rsi(close, 14)),
            "volume": _last(hist["Volume"]),
        }

        macd_data = _macd(close)
        indicators.update(macd_data)

        try:
            atr_val = _last(_atr(hist, 14))
        except Exception:
            atr_val = None
        indicators["atr_14"] = atr_val

        return {"ok": True, "data": indicators, "error": None, "meta": {"source": "yfinance"}}

    except Exception as exc:
        logger.exception("calculate_indicators failed for %s", ticker)
        return {"ok": False, "data": None, "error": str(exc), "meta": {"ticker": ticker}}
