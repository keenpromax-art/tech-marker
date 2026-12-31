"""Backtest of the BUY / SELL signals (pure pandas, no Streamlit).

Walks through past candles one at a time. At each candle the zones, trend and grade are
worked out from candles up to that point only, exactly as the chart would have shown them
when that candle closed. The candles after it then decide how the signal ended.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd

import levels as L

MIN_BARS = 150       # candles needed before the first signal is trusted
ENTRY_BARS = 15      # the chart drops a signal after 15 candles, so an entry must come by then
MIN_TRADES = 30      # fewer finished trades than this says very little


@dataclass
class Trade:
    symbol: str
    signal_time: pd.Timestamp
    side: str                      # long | short
    grade: str
    pattern: str
    entry: float
    stop: float
    target: float
    rr: float                      # planned reward : risk
    result: str = "waiting"        # target hit | stopped | open | waiting | cancelled | not reached | gapped past
    fill: float | None = None      # real entry price (worse than `entry` after a gap)
    entry_time: pd.Timestamp | None = None
    exit_price: float | None = None
    exit_time: pd.Timestamp | None = None
    bars_held: int | None = None
    r: float | None = None         # profit or loss after costs, in multiples of the planned risk


def htf_as_of(df: pd.DataFrame, htf: pd.DataFrame | None, i: int, max_bars: int = 600) -> pd.DataFrame | None:
    """Higher-timeframe candles as they looked when chart candle `i` closed.

    Yahoo's stored candle for the current week or day already contains its future, so that
    one is rebuilt from the chart candles seen so far."""
    if htf is None:
        return None
    k = int(htf.index.searchsorted(df.index[i], side="right")) - 1
    if k < 0:
        return None
    done = htf.iloc[max(0, k + 1 - max_bars):k]
    first = int(df.index.searchsorted(htf.index[k], side="left"))
    part = df.iloc[first:i + 1]
    now = pd.DataFrame({"Open": part["Open"].iloc[0], "High": part["High"].max(), "Low": part["Low"].min(),
                        "Close": part["Close"].iloc[-1], "Volume": part["Volume"].sum()}, index=[htf.index[k]])
    return pd.concat([done, now])


def signals_at(df: pd.DataFrame, htf: pd.DataFrame | None, i: int, *, lookback: int = 600,
               swing_len: int = 5, zone_tol_atr: float = 0.5, max_zones: int = 4) -> list[L.Setup]:
    """Signals the chart would have shown on candle `i`, at the moment it closed."""
    win = df.iloc[max(0, i + 1 - lookback):i + 1]
    pats = [p for p in L.detect_patterns(win, lookback=1) if p.bias != "neutral"]
    if not pats:
        return []
    swings, zones, htf_zones = L.find_zones(win, htf_as_of(df, htf, i), swing_len, zone_tol_atr, max_zones)
    zones = zones + htf_zones
    L.tag_patterns_at_zones(win, pats, zones)
    return L.grade_setups(win, pats, zones, L.structure_trend(swings), recent=1)


def play_out(df: pd.DataFrame, i: int, t: Trade, cost_pct: float = 0.0, entry_bars: int = ENTRY_BARS) -> Trade:
    """Follow a signal from candle `i` + 1 until it ends, filling in the trade.

    When one candle covers both the stop and the entry or target, the order is unknown, so
    the stop is assumed first. Gaps fill at the open, which can cost more than the planned risk."""
    sg = 1 if t.side == "long" else -1            # flip prices so a short reads like a long
    entry, stop, target = sg * t.entry, sg * t.stop, sg * t.target
    o = df["Open"].to_numpy()
    hi, lo = (df["High"].to_numpy(), df["Low"].to_numpy()) if sg == 1 else (-df["Low"].to_numpy(), -df["High"].to_numpy())
    fill = None
    entered_at = 0

    def close_at(j, price, result):
        t.result, t.exit_price, t.exit_time = result, sg * price, df.index[j]
        t.bars_held = j - entered_at
        cost = cost_pct / 100 * abs(fill)
        t.r = (price - fill - cost) / (entry - stop)
        return t

    for j in range(i + 1, len(df)):
        op = sg * o[j]
        at_open = fill is not None                # already in the trade when this candle opened
        if fill is None:
            if j > i + entry_bars:
                t.result = "not reached"
                return t
            if op <= stop or (lo[j] <= stop and hi[j] < entry):
                t.result = "cancelled"
                return t
            if op >= target:
                t.result = "gapped past"
                return t
            if hi[j] < entry:
                continue
            fill, entered_at = max(entry, op), j
            t.fill, t.entry_time = sg * fill, df.index[j]
        if lo[j] <= stop:
            return close_at(j, min(stop, op) if at_open else stop, "stopped")
        if hi[j] >= target:
            return close_at(j, max(target, op) if at_open else target, "target hit")
    t.result = "waiting" if fill is None else "open"
    return t


def run(df: pd.DataFrame, htf: pd.DataFrame | None = None, symbol: str = "", *, cost_pct: float = 0.0,
        lookback: int = 600, swing_len: int = 5, zone_tol_atr: float = 0.5, max_zones: int = 4) -> list[Trade]:
    """Every signal with a target that appeared in `df`, and how it ended."""
    if len(df) <= MIN_BARS:
        raise ValueError(f"Need more than {MIN_BARS} candles to backtest, got {len(df)}.")
    out = []
    for i in range(MIN_BARS, len(df) - 1):
        for s in signals_at(df, htf, i, lookback=lookback, swing_len=swing_len,
                            zone_tol_atr=zone_tol_atr, max_zones=max_zones):
            if s.target is None:                  # nothing to aim for, so it can't be scored
                continue
            t = Trade(symbol, s.time, s.side, s.grade, s.pattern, s.entry, s.stop, s.target, s.rr)
            out.append(play_out(df, i, t, cost_pct))
    return out


def to_frame(trades: list[Trade]) -> pd.DataFrame:
    return pd.DataFrame([asdict(t) for t in trades], columns=list(Trade.__dataclass_fields__))


def summarize(trades: pd.DataFrame) -> dict:
    """Headline numbers for a set of trades (the frame from `to_frame`)."""
    done = trades[trades["result"].isin(["target hit", "stopped"])]
    n = len(done)
    out = {"signals": len(trades), "finished": n, "open": int((trades["result"] == "open").sum()),
           "hit_rate": None, "breakeven": None, "avg_r": None, "total_r": 0.0, "margin": None}
    if n:
        r = done["r"].astype(float)
        out["hit_rate"] = float((done["result"] == "target hit").mean() * 100)
        # hit rate at which these wins and losses would cancel out
        wins, losses = r[done["result"] == "target hit"], r[done["result"] == "stopped"]
        if len(wins) and len(losses) and wins.mean() > losses.mean():
            out["breakeven"] = float(-losses.mean() / (wins.mean() - losses.mean()) * 100)
        out["avg_r"], out["total_r"] = float(r.mean()), float(r.sum())
        if n > 1:
            out["margin"] = float(1.96 * r.std(ddof=1) / np.sqrt(n))      # 95% range around avg_r
    return out


def verdict(s: dict) -> tuple[str, str]:
    """(kind, sentence) where kind is "few" | "good" | "bad" | "unclear"."""
    if s["finished"] < MIN_TRADES:
        return "few", (f"Only {s['finished']} finished trades. That is too few to judge the signals; "
                       "add more symbols or a timeframe with more history.")
    a, m = s["avg_r"], s["margin"]
    if a - m > 0:
        return "good", f"In this test the signals made money: {a:+.2f}R per trade on average, after costs."
    if a + m < 0:
        return "bad", f"In this test the signals lost money: {a:+.2f}R per trade on average, after costs."
    return "unclear", (f"No clear edge: {a:+.2f}R per trade on average after costs, which is close enough "
                       "to zero to be luck.")
