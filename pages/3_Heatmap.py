"""Watchlist heatmap: change (%) or trend score across timeframes for every symbol."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from config import TIMEFRAMES, WATCHLISTS, DISCLAIMER
from data import DataError
import services as sv
import ui

st.set_page_config(page_title="Heatmap · Auto TA", page_icon="🗺️", layout="wide")
ui.setup()

HEAT_TFS = ["15 min", "1 hour", "4 hour", "Daily", "Weekly"]

with st.sidebar:
    wl = st.selectbox("Watchlist", list(WATCHLISTS) + ["Custom"])
    default = "\n".join(WATCHLISTS.get(wl, []))
    syms_txt = st.text_area("Symbols (one per line, edit freely)", default, height=220, key=f"hm_{wl}")
    tfs_pick = st.multiselect("Timeframes", HEAT_TFS, default=HEAT_TFS)
    metric = st.selectbox("Metric", ["Change %", "Trend score"])
    demo = st.toggle("Demo data (offline)", False, help="Synthetic candles, for testing without internet.")
    st.caption(DISCLAIMER)

symbols = list(dict.fromkeys(s.strip().upper() for s in syms_txt.replace(",", "\n").splitlines() if s.strip()))


@st.cache_data(ttl=300, show_spinner=False)
def heat_scan(syms: tuple[str, ...], tfs: tuple[str, ...], demo: bool, metric: str) -> pd.DataFrame:
    rows = []
    for sym in syms:
        for tf in tfs:
            try:
                _, an = sv.run_analysis(sym, tf, demo, 300, sv.default_swing(tf), 0.5, 4, 3.0, use_htf=False)
            except (DataError, ValueError):
                continue
            rows.append({"symbol": sym, "tf": tf,
                         "value": round(an.change_pct, 2) if metric == "Change %" else float(an.trend_score)})
    return pd.DataFrame(rows)


if st.button(f"Build heatmap ({len(symbols)} symbols × {len(tfs_pick)} timeframes)", type="primary",
             disabled=not symbols or not tfs_pick):
    with st.spinner("Scanning symbols…"):
        st.session_state.heat = heat_scan(tuple(symbols), tuple(tfs_pick), demo, metric)
        st.session_state.heat_meta = dict(metric=metric, tfs=list(tfs_pick), symbols=list(symbols))

res = st.session_state.get("heat")
meta = st.session_state.get("heat_meta")
if res is not None and meta:
    st.html(
        '<div class="dash-head"><div><div class="dash-title">Watchlist heatmap</div>'
        f'<div class="dash-sub">{len(meta["symbols"])} symbols · {len(meta["tfs"])} timeframes · '
        f'{meta["metric"]}</div></div></div>'
    )
    long = res.dropna(subset=["value"]).copy()
    if long.empty:
        st.warning("Nothing could be scanned. Check the symbols or switch on demo data.")
        st.stop()
    long["tf"] = pd.Categorical(long["tf"], categories=meta["tfs"], ordered=True)
    long["symbol"] = pd.Categorical(long["symbol"], categories=meta["symbols"], ordered=True)

    if meta["metric"] == "Change %":
        m = max(abs(float(long["value"].min())), abs(float(long["value"].max())), 0.01)
        lo, hi = -m, m
        fmt_str = "+.2f"
    else:
        lo, hi = -100.0, 100.0
        fmt_str = "+d"
    midpoint = lo + 0.62 * (hi - lo)

    base = alt.Chart(long).encode(
        x=alt.X("tf:N", title=None, sort=meta["tfs"],
                axis=alt.Axis(labelAngle=0, labelColor="#c9d1d9", labelFontSize=12)),
        y=alt.Y("symbol:N", title=None, sort=meta["symbols"],
                axis=alt.Axis(labelColor="#c9d1d9", labelFontSize=12)),
        tooltip=[alt.Tooltip("symbol:N", title="Symbol"), alt.Tooltip("tf:N", title="Timeframe"),
                 alt.Tooltip("value:Q", title=meta["metric"], format=fmt_str)],
    )
    rect = base.mark_rect(cornerRadius=4, stroke="#0e1117", strokeWidth=2).encode(
        color=alt.Color("value:Q", title=meta["metric"], scale=alt.Scale(
            domain=[lo, hi], range=["#0d1b2a", "#1e3a8a", "#3b82f6", "#93c5fd"], clamp=True)))
    txt = base.mark_text(fontSize=10, fontWeight=600).encode(
        text=alt.Text("value:Q", format=fmt_str),
        color=alt.condition(alt.datum.value > midpoint, alt.value("#0b1220"), alt.value("#e6edf3")))
    chart = (rect + txt).properties(height=max(220, 36 * len(meta["symbols"]))).configure_view(stroke=None) \
        .configure_axis(grid=False, domain=False, ticks=False) \
        .configure_legend(labelColor="#8b949e", titleColor="#8b949e", gradientLength=160)
    st.altair_chart(chart, width="stretch", theme=None)

    c = st.columns([3, 2, 2])
    pick = c[0].selectbox("Open chart for", meta["symbols"], key="hm_pick")
    tfpick = c[1].selectbox("Timeframe", list(TIMEFRAMES), index=list(TIMEFRAMES).index("Daily"), key="hm_tf")
    if c[2].button(f"Open {pick} chart", type="primary"):
        st.session_state.symbol = pick
        st.session_state.tf = tfpick
        st.switch_page("app.py")
    st.caption("Darker = weaker / lower, brighter blue = stronger / higher. Values are the latest candle change "
               "for Change %, or the trend score (−100…+100) for Trend score.")
else:
    st.html(
        '<div class="dash-head"><div><div class="dash-title">Watchlist heatmap</div>'
        '<div class="dash-sub">Pick a watchlist on the left and build the heatmap.</div></div></div>'
    )
