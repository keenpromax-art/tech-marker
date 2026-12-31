"""Cached data access shared by every page."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import data
from config import TIMEFRAMES, CACHE_TTL
from levels import analyze, Analysis

FAST = {k for k, v in CACHE_TTL.items() if v <= 60}


@st.cache_data(ttl=50, show_spinner=False, max_entries=200)
def _fetch_fast(symbol, interval, period):
    return data.fetch(symbol, interval, period)


@st.cache_data(ttl=600, show_spinner=False, max_entries=400)
def _fetch_slow(symbol, interval, period):
    return data.fetch(symbol, interval, period)


def _demo_for(symbol: str, tf: str) -> pd.DataFrame:
    spec = TIMEFRAMES[tf]
    base = data.demo(symbol, spec["base"], n=600 * max(1, spec["every"]))
    return data.combine_intraday(base, spec["every"]) if spec["every"] > 1 else base


def get_candles(symbol: str, tf: str, demo: bool = False, max_bars: int | None = None) -> pd.DataFrame:
    """Candles for any timeframe label in config.TIMEFRAMES (builds 10m/45m/2h/4h)."""
    spec = TIMEFRAMES[tf]
    if demo:
        df = _demo_for(symbol, tf)
    else:
        f = _fetch_fast if spec["base"] in FAST else _fetch_slow
        df = f(symbol.strip().upper(), spec["base"], spec["period"])
        if spec["every"] > 1:
            df = data.combine_intraday(df, spec["every"])
    if max_bars:
        df = df.iloc[-max_bars:]
    return df


def get_htf(symbol: str, tf: str, demo: bool = False, max_bars: int | None = 600) -> pd.DataFrame | None:
    htf = TIMEFRAMES[tf]["htf"]
    if not htf:
        return None
    try:
        return get_candles(symbol, htf, demo, max_bars=max_bars)
    except data.DataError:
        return None


def default_swing(tf: str) -> int:
    return 4 if TIMEFRAMES[tf]["intraday"] else 5


def run_analysis(symbol: str, tf: str, demo: bool, max_bars: int, swing: int, tol: float,
                 per_side: int, fib_th: float, use_htf: bool = True) -> tuple[pd.DataFrame, Analysis]:
    df = get_candles(symbol, tf, demo, max_bars)
    htf = get_htf(symbol, tf, demo) if use_htf else None
    an = analyze(df, htf, swing_len=swing, zone_tol_atr=tol, max_zones=per_side,
                 fib_thresh_atr=fib_th, intraday=TIMEFRAMES[tf]["intraday"])
    return df, an


def decimals_for(price: float) -> int:
    if price < 1:
        return 5
    if price < 20:
        return 4
    return 2
