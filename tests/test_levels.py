"""Run with:  python -m pytest -q"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import levels as L          # noqa: E402
import data as D            # noqa: E402


def ohlc_from_path(path, wick=0.3, vol=1000.0, start="2026-01-01", freq="B"):
    c = np.asarray(path, float)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + wick
    lo = np.minimum(o, c) - wick
    idx = pd.date_range(start, periods=len(c), freq=freq)
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": vol}, index=idx)


def range_market(n_cycles=6, lo=100.0, hi=110.0, step=1.0):
    """Price oscillating between ~100 and ~110: support ~100, resistance ~110."""
    up = np.arange(lo, hi + 1e-9, step)
    dn = up[::-1][1:-1]
    one = np.r_[up, dn]
    path = np.tile(one, n_cycles)
    return np.r_[path, np.linspace(lo, (lo + hi) / 2, 6)]   # finish mid-range


# ---------------------------------------------------------------- swings
def test_swings_find_known_peaks_and_troughs():
    df = ohlc_from_path(range_market())
    sw = L.find_swings(df, 3)
    highs = [s.price for s in sw if s.kind == "high"]
    lows = [s.price for s in sw if s.kind == "low"]
    assert len(highs) >= 5 and len(lows) >= 5
    assert all(abs(h - 110.3) < 0.01 for h in highs)
    assert all(abs(x - 99.7) < 0.01 for x in lows)


def test_structure_labels_uptrend():
    path = []
    base = 100
    for k in range(6):                                # zigzag stepping higher
        path += list(np.linspace(base, base + 10, 8)) + list(np.linspace(base + 10, base + 4, 6))
        base += 4
    df = ohlc_from_path(path)
    sw = L.label_structure(L.find_swings(df, 2))
    assert L.structure_trend(sw) == "uptrend"


# ---------------------------------------------------------------- zones
def test_zones_at_range_edges():
    df = ohlc_from_path(range_market())
    sw = L.find_swings(df, 3)
    zones = L.build_zones(df, sw, tol_atr=0.5, max_per_side=3)
    sup = L.nearest(zones, df["Close"].iloc[-1], "support")
    res = L.nearest(zones, df["Close"].iloc[-1], "resistance")
    assert sup is not None and res is not None
    assert sup.low <= 99.8 <= sup.high + 0.5
    assert res.low - 0.5 <= 110.2 <= res.high
    assert sup.touches >= 5 and res.touches >= 5
    assert 0 <= sup.score <= 100


def test_zone_width_is_capped():
    df = ohlc_from_path(np.r_[np.linspace(100, 200, 120), np.linspace(200, 150, 40)])
    sw = L.find_swings(df, 2)
    a = float(L.atr(df).iloc[-1])
    for z in L.build_zones(df, sw, tol_atr=0.5, min_touches=1):
        assert z.high - z.low <= 0.5 * a + 0.15 * a + 1e-6


def test_role_flip_detected():
    # resistance at ~110 for a while, then breakout and trend higher: zone becomes support (flipped)
    path = np.r_[range_market(4), np.linspace(105, 125, 25)]
    df = ohlc_from_path(path)
    zones = L.build_zones(df, L.find_swings(df, 3), max_per_side=4)
    z110 = [z for z in zones if z.low - 1 <= 110.3 <= z.high + 1]
    assert z110 and z110[0].role == "support" and z110[0].flipped


# ---------------------------------------------------------------- liquidity
def test_equal_highs_and_sweep():
    df = ohlc_from_path(range_market(4))
    sw = L.find_swings(df, 3)
    pools = L.equal_levels(df, sw)
    bsl = [p for p in pools if p.side == "BSL"]
    ssl = [p for p in pools if p.side == "SSL"]
    assert bsl and ssl
    assert bsl[0].status == "resting" and bsl[0].count >= 3
    # add a wick above the highs that closes back inside → sweep
    df2 = df.copy()
    t = df2.index[-1] + pd.offsets.BDay(1)
    df2.loc[t] = [108, 111.5, 107.5, 108.5, 3000]
    lvl = L.equal_levels(df2, sw)
    assert any(p.side == "BSL" and p.status == "swept" for p in lvl)


def test_period_levels_intraday():
    idx = pd.DatetimeIndex([t for d in ("2026-12-22", "2026-12-23", "2026-12-24")
                            for t in pd.date_range(f"{d} 09:15", f"{d} 15:25", freq="5min")])
    c = 100 + np.sin(np.arange(len(idx)) / 6)
    df = ohlc_from_path(c).set_axis(idx)
    lv = L.period_levels(df, intraday=True)
    kinds = {x.kind for x in lv}
    assert {"prev day high", "prev day low"} <= kinds


# ---------------------------------------------------------------- fibonacci
def test_fib_up_leg_levels():
    path = np.r_[np.linspace(100, 80, 30), np.linspace(80, 120, 40), np.linspace(120, 112, 10)]
    df = ohlc_from_path(path, wick=0.2)
    f = L.auto_fib(df, thresh_atr=3)
    assert f is not None and f.direction == "up"
    assert abs(f.start_price - 79.8) < 0.5 and abs(f.end_price - 120.2) < 0.5
    mid = (f.start_price + f.end_price) / 2
    assert abs(f.levels["50.0%"] - mid) < 1e-6
    assert f.levels["61.8%"] < f.levels["50.0%"] < f.levels["38.2%"]


def test_fib_down_leg():
    path = np.r_[np.linspace(80, 120, 30), np.linspace(120, 90, 40), np.linspace(90, 96, 8)]
    f = L.auto_fib(ohlc_from_path(path, wick=0.2), 3)
    assert f.direction == "down"
    assert f.levels["61.8%"] > f.levels["38.2%"]


# ---------------------------------------------------------------- patterns
def _with_candles(extra):
    base = ohlc_from_path(np.linspace(120, 100, 30), wick=0.4)
    for k, (o, h, l, c) in enumerate(extra):
        base.loc[base.index[-1] + pd.offsets.BDay(1)] = [o, h, l, c, 1000]
    return base


def test_bullish_engulfing_detected():
    df = _with_candles([(100.5, 100.8, 98.8, 99.0), (98.8, 101.6, 98.6, 101.4)])
    names = [p.name for p in L.detect_patterns(df)]
    assert "Bullish engulfing" in names


def test_hammer_after_decline():
    df = _with_candles([(99.6, 99.9, 95.5, 99.8)])
    names = [p.name for p in L.detect_patterns(df)]
    assert names[-1] == "Hammer"


def test_shooting_star_after_rise():
    base = ohlc_from_path(np.linspace(100, 120, 30), wick=0.4)
    base.loc[base.index[-1] + pd.offsets.BDay(1)] = [120.3, 124.5, 120.0, 120.1, 1000]
    assert L.detect_patterns(base)[-1].name == "Shooting star"


# ---------------------------------------------------------------- sizing & grading
def test_position_size_matches_guide_example():
    ps = L.position_size(500000, 1, 250, 240)
    assert ps["qty"] == 500 and ps["actual_risk"] == 5000


def test_position_size_respects_lots():
    ps = L.position_size(500000, 1, 24290, 24430, lot_size=75)
    assert ps["qty"] == 0        # one lot would risk 10,500 > 5,000


def test_full_analysis_runs_on_demo_for_every_timeframe():
    from config import TIMEFRAMES
    for tf, spec in TIMEFRAMES.items():
        base = D.demo("TEST", spec["base"], n=600)
        df = D.combine_intraday(base, spec["every"]) if spec["every"] > 1 else base
        an = L.analyze(df.iloc[-500:], None, intraday=spec["intraday"])
        assert -100 <= an.trend_score <= 100
        assert an.regime in {"trending", "ranging", "transitional"}
        for s in an.setups:
            assert s.grade in {"A+", "A", "B", "C"}


def test_combine_intraday_45m_aligns_to_open():
    idx = []
    for d in ["2026-12-23", "2026-12-24"]:
        idx += list(pd.date_range(f"{d} 09:15", f"{d} 15:15", freq="15min"))
    df = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 10.0},
                      index=pd.DatetimeIndex(idx))
    out = D.combine_intraday(df, 3)
    assert [t.strftime("%H:%M") for t in out.index[:3]] == ["09:15", "10:00", "10:45"]
    assert out["Volume"].iloc[0] == 30


def test_analyze_rejects_tiny_data():
    with pytest.raises(ValueError):
        L.analyze(ohlc_from_path(np.linspace(1, 2, 10)))
