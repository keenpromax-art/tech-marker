"""Data fetching (yfinance) plus a deterministic demo-data generator."""
from __future__ import annotations

import zlib
import numpy as np
import pandas as pd

COLS = ["Open", "High", "Low", "Close", "Volume"]


class DataError(Exception):
    pass


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):           # yf.download style columns
        df = df.copy()
        df.columns = df.columns.get_level_values(0)
    missing = [c for c in COLS if c not in df.columns]
    if missing:
        raise DataError(f"Missing columns from data source: {missing}")
    df = df[COLS].astype(float).dropna(subset=["Open", "High", "Low", "Close"])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df["Volume"] = df["Volume"].fillna(0)
    # Show candles in the exchange's local time: drop the timezone but keep wall-clock time.
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    return df


def fetch(symbol: str, interval: str, period: str) -> pd.DataFrame:
    """Download candles from Yahoo Finance via yfinance."""
    try:
        import yfinance as yf
    except ImportError as e:                               # pragma: no cover
        raise DataError("yfinance is not installed: pip install yfinance") from e
    symbol = symbol.strip().upper()
    if not symbol:
        raise DataError("Enter a symbol.")
    try:
        raw = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False,
                                        actions=False)
    except Exception as e:                                 # network, rate limit, bad symbol
        raise DataError(f"Could not download {symbol}: {e}") from e
    if raw is None or raw.empty:
        raise DataError(f"No data for '{symbol}' at {interval}. Check the symbol "
                        "(NSE needs .NS, BSE needs .BO, indices start with ^) or try a "
                        "longer timeframe.")
    return _clean(raw)


def fetch_info(symbol: str) -> dict:
    """Light metadata (name, currency). Never raises."""
    try:
        import yfinance as yf
        fi = yf.Ticker(symbol).fast_info
        return {"currency": getattr(fi, "currency", None) or "", "exchange": getattr(fi, "exchange", None) or ""}
    except Exception:
        return {"currency": "", "exchange": ""}


# ----------------------------------------------------------------------------
# Demo data: realistic-looking candles so the app works offline
# ----------------------------------------------------------------------------
_FREQ = {"1m": "1min", "2m": "2min", "5m": "5min", "15m": "15min", "30m": "30min",
         "1h": "60min", "60m": "60min", "90m": "90min", "1d": "B", "1wk": "W-FRI", "1mo": "ME"}


def demo(symbol: str, interval: str, n: int = 400, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Deterministic synthetic OHLCV with trends, ranges and pullbacks."""
    seed = zlib.crc32(f"{symbol}|{interval}".encode())
    rng = np.random.default_rng(seed)
    end = end or pd.Timestamp("2026-12-24 15:15")
    freq = _FREQ.get(interval, "B")
    if interval in ("1d", "1wk", "1mo"):
        end = end.normalize()
    idx = pd.date_range(end=end, periods=n, freq=freq)
    vol = 0.012 if interval in ("1d", "1wk", "1mo") else 0.0025
    # regime-switching drift: up, range, down, up...
    drift = np.zeros(n)
    pos = 0
    while pos < n:
        L = int(rng.integers(40, 110))
        drift[pos:pos + L] = rng.choice([0.0015, 0.0, -0.0012, 0.001]) * (vol / 0.012)
        pos += L
    ret = drift + rng.normal(0, vol, n)
    base = 1000 + (seed % 2000)
    close = base * np.exp(np.cumsum(ret))
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, vol * 0.25, n))
    wick = np.abs(rng.normal(0, vol * 0.6, (2, n))) * close
    high = np.maximum(open_, close) + wick[0]
    low = np.minimum(open_, close) - wick[1]
    volume = (rng.lognormal(13, 0.35, n) * (1 + 4 * np.abs(ret) / vol * 0.15)).round()
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)


AGG = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}


def combine_intraday(df: pd.DataFrame, every: int) -> pd.DataFrame:
    """Combine `every` consecutive intraday candles into one, restarting the
    count each trading day so buckets line up with the session open
    (e.g. 45m on NSE = 9:15, 10:00, 10:45 ...). Works for any exchange and for
    24-hour markets like crypto."""
    if every <= 1 or df.empty:
        return df
    day = df.index.normalize()
    pos_in_day = df.groupby(day).cumcount().to_numpy()
    bucket = pos_in_day // every
    key = pd.MultiIndex.from_arrays([day, bucket])
    g = df.groupby(key, sort=True)
    out = g.agg(AGG)
    out.index = g.apply(lambda x: x.index[0]).to_numpy()
    out.index = pd.DatetimeIndex(out.index)
    return out.sort_index()


def resample(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Calendar resample (used to build demo higher-timeframe data)."""
    rule = _FREQ.get(interval, "B").replace("B", "D")
    return df.resample(rule).agg(AGG).dropna()
