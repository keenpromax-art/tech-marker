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


@pytest.mark.parametrize("bars, status, event", [
    ([(109, 108)], "resting", None),
    ([(111, 109)], "swept", 1),
    ([(111, 109), (112, 109)], "swept", 1),
    ([(111, 109), (109, 108), (113, 112)], "taken", 3),      # swept first, closed beyond later
    ([(113, 112), (109, 108)], "taken", 1),
])
def test_level_status_both_sides(bars, status, event):
    df = pd.DataFrame([(110, 109)] + bars, columns=["High", "Close"]).assign(Low=100.0)
    assert L._check_level(df, 110, "BSL", 0) == (status, event)
    mirrored = pd.DataFrame({"Low": 220 - df["High"], "Close": 220 - df["Close"], "High": 120.0})
    assert L._check_level(mirrored, 110, "SSL", 0) == (status, event)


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


# ---------------------------------------------------------------- chart points
def test_liquidity_levels_know_the_candles_that_formed_them():
    df = ohlc_from_path(range_market(4))
    for p in L.equal_levels(df, L.find_swings(df, 3)) + L.period_levels(df, intraday=False):
        assert len(p.touch_times) == p.count
        col = "High" if p.side == "BSL" else "Low"
        assert all(abs(df.loc[t, col] - p.price) < 0.5 for t in p.touch_times)


@pytest.mark.parametrize("bars, expected", [
    ([], "waiting"),
    ([(104, 101)], "waiting"),
    ([(106, 101)], "open"),
    ([(106, 101), (116, 104)], "target hit"),
    ([(106, 101), (104, 94)], "stopped"),
    ([(104, 94), (120, 100)], "cancelled"),
    ([(116, 94)], "stopped"),                    # one candle covers everything: assume the worse
])
def test_setup_status_long_and_short(bars, expected):
    df = pd.DataFrame([(103, 100)] + bars, columns=["High", "Low"])
    assert L.setup_status(df, 0, "long", 105, 95, 115) == expected
    mirrored = pd.DataFrame({"High": 200 - df["Low"], "Low": 200 - df["High"]})
    assert L.setup_status(mirrored, 0, "short", 95, 105, 85) == expected


def test_chart_payload_has_buy_sell_points():
    from chart import build_payload
    df = D.demo("TEST", "1d", n=500)
    an = L.analyze(df)
    mk = lambda grade, status: L.Setup(df.index[-3], "Hammer", "long", 105.0, 95.0, 125.0, 2.0, grade, [], status)
    texts = lambda p: [m["text"] for m in p["markers"]]
    an.setups = [mk("A", "waiting"), mk("C", "waiting")]
    p = build_payload(df, an, {"buy_sell": True})
    assert texts(p) == ["BUY A (waiting)"] and p["plan"]["entry"] == 105.0
    assert all(a["high"] < an.price if a["side"] == "buy" else a["low"] > an.price for a in p["areas"])
    assert "BUY C (waiting)" in texts(build_payload(df, an, {"buy_sell": True, "buy_sell_weak": True}))
    an.setups = [mk("A", "stopped")]
    p = build_payload(df, an, {"buy_sell": True})
    assert p["plan"] is None and texts(p) == [""]      # finished setups keep a small unlabelled arrow
    off = build_payload(df, an, {})
    assert not off["areas"] and not off["markers"]


# ---------------------------------------------------------------- FVG, OB, profile, VWAP
def test_fair_value_gap_bullish_and_filled():
    idx = pd.date_range("2026-01-01", periods=6, freq="B")
    df = pd.DataFrame({
        "Open":  [10, 10, 10.5, 13.5, 14.5, 12.0],
        "High":  [10.5, 10.5, 14.0, 15.0, 15.5, 13.0],
        "Low":   [9.5, 9.5, 10.5, 12.5, 13.5, 9.0],
        "Close": [10, 10, 13.5, 14.5, 15.0, 10.0],
        "Volume": 1000.0,
    }, index=idx)
    gaps = L.fair_value_gaps(df)
    bull = [g for g in gaps if g.side == "bullish"]
    assert bull and bull[0].low == 10.5 and bull[0].high == 12.5
    assert bull[0].filled                       # last candle traded back through the gap
    # truncate before the fill -> unfilled
    assert not L.fair_value_gaps(df.iloc[:5])[0].filled


def test_order_block_supply_when_price_drops_and_holds():
    idx = pd.date_range("2026-01-01", periods=7, freq="B")
    df = pd.DataFrame({
        "Open":  [10, 10, 19, 18, 16, 14, 13],
        "High":  [10.5, 10.5, 20, 18.5, 16.5, 14.5, 13.5],
        "Low":   [9.5, 9.5, 18, 16, 14, 12.5, 12],
        "Close": [10, 10, 18.5, 16.5, 14.5, 13, 12.5],
        "Volume": 1000.0,
    }, index=idx)
    sw = [L.Swing(2, idx[2], 20.0, "high")]
    obs = L.order_blocks(df, sw)
    assert len(obs) == 1 and obs[0].side == "bearish"
    assert obs[0].high == 20.0 and obs[0].low == 18.0 and not obs[0].broken


def test_volume_profile_and_vwap():
    idx = pd.date_range("2026-01-01", periods=40, freq="B")
    df = pd.DataFrame({"Open": 10, "High": 11, "Low": 9, "Close": 10, "Volume": 100.0}, index=idx)
    vp = L.volume_profile(df, bins=8)
    assert vp is not None
    assert 9 <= vp["va_low"] <= vp["va_high"] <= 11
    assert 9 <= vp["poc"] <= 11
    assert abs(sum(b["pct"] for b in vp["bars"]) - 1) < 1e-6
    # VWAP resets per session on intraday frames
    idx2 = pd.date_range("2026-01-01 09:15", periods=2, freq="15min").append(
        pd.date_range("2026-01-02 09:15", periods=2, freq="15min"))
    px = [10, 10, 20, 20]
    df2 = pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 100.0}, index=idx2)
    vw_intra = L.vwap(df2, intraday=True)
    assert abs(vw_intra.iloc[-1] - 20) < 1e-9          # day 2 reset
    assert abs(L.vwap(df2, intraday=False).iloc[-1] - 15) < 1e-9


def test_summary_brief_mentions_setup_and_levels():
    from summary import brief
    df = D.demo("TEST", "1d", n=500)
    an = L.analyze(df)
    an.setups = [L.Setup(df.index[-3], "Hammer", "long", 105.0, 95.0, 125.0, 3.0, "A", [], "waiting")]
    b = brief(an)
    assert b["tone"] in ("bullish", "bearish", "neutral")
    assert b["headline"] and len(b["lines"]) >= 3
    text = " ".join(b["lines"])
    assert "Latest setup: Hammer BUY" in text and "RSI" in text


def test_chart_payload_includes_profile_vwap_and_fvg_ob():
    from chart import build_payload
    df = D.demo("TEST", "1d", n=500)
    an = L.analyze(df)
    p = build_payload(df, an, {"volume_profile": True, "vwap": True, "fvg_ob": True})
    assert p["vp"] is not None and p["vp"]["bars"]
    assert len(p["vwap"]) == len(df)
    assert isinstance(p["fvgs"], list) and len(p["fvgs"]) <= 2
    assert isinstance(p["obs"], list) and len(p["obs"]) <= 2
    off = build_payload(df, an, {})
    assert off["vp"] is None and off["vwap"] == [] and off["fvgs"] == [] and off["obs"] == []
