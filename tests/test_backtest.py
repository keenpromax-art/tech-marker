"""Run with:  python -m pytest -q"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backtest as B        # noqa: E402
import data as D            # noqa: E402
import levels as L          # noqa: E402

SIGNAL = (100, 103, 99, 102)


def play(bars, side="long", **kw):
    """Entry 105, stop 95, target 125 on made-up candles; a short is the mirror image around 100."""
    df = pd.DataFrame([SIGNAL] + bars, columns=["Open", "High", "Low", "Close"],
                      index=pd.date_range("2026-01-01", periods=len(bars) + 1))
    e, s, t = 105, 95, 125
    if side == "short":
        df = pd.DataFrame({"Open": 200 - df["Open"], "High": 200 - df["Low"], "Low": 200 - df["High"],
                           "Close": 200 - df["Close"]})
        e, s, t = 95, 105, 75
    return B.play_out(df, 0, B.Trade("X", df.index[0], side, "A", "Hammer", e, s, t, 2.0), **kw)


@pytest.mark.parametrize("side", ["long", "short"])
@pytest.mark.parametrize("bars, result, r", [
    ([], "waiting", None),
    ([(102, 106, 101, 104)], "open", None),
    ([(102, 106, 101, 104), (104, 126, 103, 120)], "target hit", 2.0),
    ([(102, 106, 101, 104), (104, 105, 94, 96)], "stopped", -1.0),
    ([(102, 106, 101, 104), (104, 126, 94, 100)], "stopped", -1.0),      # both in one candle: assume the worse
    ([(102, 106, 101, 104), (90, 92, 88, 91)], "stopped", -1.5),         # gap through the stop costs more
    ([(110, 126, 108, 120)], "target hit", 1.5),                         # gap past the entry earns less
    ([(102, 104, 94, 96), (100, 130, 99, 128)], "cancelled", None),
    ([(90, 126, 88, 120)], "cancelled", None),
    ([(127, 130, 126, 128)], "gapped past", None),
    ([(100, 101, 99, 100)] * 15 + [(100, 130, 99, 128)], "not reached", None),
])
def test_play_out(bars, result, r, side):
    t = play(bars, side)
    assert t.result == result
    assert t.r == (None if r is None else pytest.approx(r))


def test_costs_reduce_the_result():
    bars = [(102, 106, 101, 104), (104, 126, 103, 120)]
    assert play(bars, cost_pct=1.0).r == pytest.approx(2.0 - 1.05 / 10)


@pytest.fixture(scope="module")
def candles():
    df = D.demo("TEST", "1d", n=500)
    return df, df.resample("W-MON", label="left", closed="left").agg(D.AGG)


def test_signals_do_not_depend_on_the_future(candles):
    df, htf = candles
    cut = 350
    # the weekly candle at the cut still holds the whole week, future days included
    past_htf = htf[htf.index <= df.index[cut - 1]]
    key = lambda trades, end: [(t.signal_time, t.side, t.grade, t.entry, t.stop, t.target)
                               for t in trades if t.signal_time < end]
    end = df.index[cut - 1]
    full, past = key(B.run(df, htf), end), key(B.run(df.iloc[:cut], past_htf), end)
    assert full and full == past
    changed = df.copy()
    changed.iloc[cut:] *= 3
    assert key(B.run(changed, changed.resample("W-MON", label="left", closed="left").agg(D.AGG)), end) == full


def test_signals_match_the_chart(candles):
    df, htf = candles
    seen = 0
    for i in range(200, 499):
        got = B.signals_at(df, htf, i)
        an = L.analyze(df.iloc[:i + 1], B.htf_as_of(df, htf, i))
        want = [s for s in an.setups if s.time == df.index[i]]
        assert got == want
        seen += len(got)
    assert seen > 5


def test_higher_timeframe_candle_is_rebuilt_without_its_future(candles):
    df, htf = candles
    i = next(k for k in range(300, 310) if df.index[k].dayofweek == 1)      # a Tuesday
    last = B.htf_as_of(df, htf, i).iloc[-1]
    assert last["High"] == df["High"].iloc[i - 1:i + 1].max() and last["Close"] == df["Close"].iloc[i]


def test_summary_and_verdict():
    def frame(wins, losses):
        mk = lambda res, r: B.Trade("X", pd.Timestamp("2026-01-01"), "long", "A", "Hammer", 1, 1, 1, 2, res, r=r)
        return B.to_frame([mk("target hit", 2.0)] * wins + [mk("stopped", -1.0)] * losses + [mk("open", None)])
    s = B.summarize(frame(20, 40))
    assert (s["signals"], s["finished"], s["open"]) == (61, 60, 1)
    assert s["hit_rate"] == pytest.approx(100 / 3) and s["breakeven"] == pytest.approx(100 / 3)
    assert B.verdict(s)[0] == "unclear"
    assert B.verdict(B.summarize(frame(50, 10)))[0] == "good"
    assert B.verdict(B.summarize(frame(5, 100)))[0] == "bad"
    assert B.verdict(B.summarize(frame(5, 5)))[0] == "few"
    assert B.verdict(B.summarize(B.to_frame([])))[0] == "few"
