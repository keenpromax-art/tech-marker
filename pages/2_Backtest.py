"""Backtest page: how often did past BUY / SELL signals reach target or stop?"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import backtest as bt
import services as sv
from config import TIMEFRAMES, WATCHLISTS, DISCLAIMER
from data import DataError
import ui

st.set_page_config(page_title="Backtest · Auto TA", page_icon="🧪", layout="wide")
ui.setup()
st.title("Signal backtest")
st.caption("Replays past candles one by one, takes every BUY / SELL signal as it first appeared, and checks "
           "whether price reached the target or the stop first.")

with st.sidebar:
    wl = st.selectbox("Watchlist", list(WATCHLISTS) + ["Custom"])
    syms_txt = st.text_area("Symbols (one per line, edit freely)", "\n".join(WATCHLISTS.get(wl, [])),
                            height=220, key=f"bt_wl_{wl}")
    tf = st.selectbox("Timeframe", list(TIMEFRAMES), index=list(TIMEFRAMES).index("Daily"))
    use_htf = st.toggle("Higher-timeframe zones", True, help="Same as the chart's switch.")
    cost = st.slider("Cost per trade, in + out (% of price)", 0.0, 1.0, 0.2, 0.05,
                     help="Brokerage, taxes and slippage together. 0.2% is an assumption: set it to what you pay.")
    demo = st.toggle("Demo data (offline)", False, help="Random candles. Tests the page, says nothing about the signals.")
    st.caption(DISCLAIMER)

symbols = list(dict.fromkeys(s.strip().upper() for s in syms_txt.replace(",", "\n").splitlines() if s.strip()))

if st.button(f"Backtest {len(symbols)} symbols", type="primary", disabled=not symbols):
    trades, errors = [], []
    bar = st.progress(0.0)
    for k, sym in enumerate(symbols):
        bar.progress(k / len(symbols), text=f"{sym} ({k + 1}/{len(symbols)})")
        try:
            df = sv.get_candles(sym, tf, demo)
            htf = sv.get_htf(sym, tf, demo, max_bars=None) if use_htf else None
            trades += bt.run(df, htf, sym, cost_pct=cost, swing_len=sv.default_swing(tf))
        except (DataError, ValueError) as e:
            errors.append(f"{sym}: {e}")
    bar.empty()
    st.session_state.bt = dict(trades=bt.to_frame(trades), errors=errors, tf=tf, cost=cost, demo=demo)

res = st.session_state.get("bt")
if res:
    if res["errors"]:
        with st.expander(f"{len(res['errors'])} symbols failed"):
            st.write("\n".join(f"- {e}" for e in res["errors"]))
    weak = st.toggle("Include weak (grade C) signals", False, help="The chart hides these by default.")
    t = res["trades"]
    if not weak:
        t = t[t["grade"] != "C"]
    if t.empty:
        st.info("No signals to score.")
        st.stop()

    s = bt.summarize(t)
    kind, text = bt.verdict(s)
    {"good": st.success, "bad": st.error}.get(kind, st.warning)(text)
    st.caption(f"{res['tf']} candles · {t['symbol'].nunique()} symbols with signals · "
               f"{t['signal_time'].min():%d %b %Y} to {t['signal_time'].max():%d %b %Y} · {res['cost']:.2f}% cost"
               + (" · **demo data, not real prices**" if res["demo"] else ""))

    pct = lambda x: "—" if x is None else f"{x:.0f}%"
    rr = lambda x: "—" if x is None else f"{x:+.2f}R"
    m = st.columns(5)
    m[0].metric("Signals", f"{s['signals']:,}")
    m[1].metric("Finished trades", f"{s['finished']:,}", help="Entry was reached, then target or stop was hit.")
    m[2].metric("Reached target", pct(s["hit_rate"]), help="Share of finished trades that hit target before stop.")
    m[3].metric("Needed to break even", pct(s["breakeven"]),
                help="With these win and loss sizes, the hit rate at which you neither gain nor lose.")
    m[4].metric("Average per trade", rr(s["avg_r"]), help="1R = the amount risked between entry and stop.")

    done = t[t["result"].isin(["target hit", "stopped"])].sort_values("exit_time")
    if not done.empty:
        st.subheader("Running total (R)")
        st.line_chart(done.groupby("exit_time")["r"].sum().cumsum().rename("Total R"), height=260)

    def split(frame: pd.DataFrame, col: str, name: str) -> pd.DataFrame:
        rows = []
        for key, g in frame.groupby(col):
            x = bt.summarize(g)
            rows.append({name: key, "Signals": x["signals"], "Finished": x["finished"], "Hit target %": x["hit_rate"],
                         "Break-even %": x["breakeven"], "Avg R": x["avg_r"], "Total R": x["total_r"]})
        return pd.DataFrame(rows).sort_values("Finished", ascending=False)

    num = {c: st.column_config.NumberColumn(format=f) for c, f in
           (("Hit target %", "%.0f"), ("Break-even %", "%.0f"), ("Avg R", "%+.2f"), ("Total R", "%+.1f"))}
    tabs = st.tabs(["By grade", "Buy vs sell", "By pattern", "By symbol", "How signals ended", "All trades"])
    sides = t.assign(side=t["side"].map({"long": "BUY", "short": "SELL"}))
    for tab, col, name in ((tabs[0], "grade", "Grade"), (tabs[2], "pattern", "Pattern"), (tabs[3], "symbol", "Symbol")):
        tab.dataframe(split(t, col, name), hide_index=True, use_container_width=True, column_config=num)
        tab.caption(f"Rows with fewer than {bt.MIN_TRADES} finished trades can look good or bad by luck.")
    tabs[1].dataframe(split(sides, "side", "Side"), hide_index=True, use_container_width=True, column_config=num)
    ends = t["result"].value_counts().rename_axis("Result").reset_index(name="Signals")
    tabs[4].dataframe(ends, hide_index=True, use_container_width=True)
    tabs[4].caption(f"cancelled = stop level passed before the entry · not reached = no entry within {bt.ENTRY_BARS} "
                    "candles · gapped past = opened beyond the target before the entry · open / waiting = still "
                    "running when the data ends. None of these count in the hit rate.")
    tabs[5].dataframe(t.sort_values("signal_time", ascending=False), hide_index=True, use_container_width=True)
    tabs[5].download_button("⬇️ Trades CSV", t.to_csv(index=False).encode(), "backtest_trades.csv", "text/csv")

    st.caption("Assumes the stop came first when one candle touches both stop and target, and fills at the open after "
               "a gap. Every signal is taken, even several at once. Past results do not promise future ones, and "
               "a watchlist of today's large companies leaves out the ones that fell away.")
