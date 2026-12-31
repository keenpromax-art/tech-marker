"""Watchlist scanner: runs the same analysis on many symbols and ranks them."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from config import TIMEFRAMES, WATCHLISTS, DISCLAIMER
from data import DataError
from levels import nearest
import services as sv
import ui

st.set_page_config(page_title="Scanner · Auto TA", page_icon="🔎", layout="wide")
ui.setup()
st.title("Watchlist scanner")
st.caption("Runs the chart's analysis on every symbol and ranks setups. Click a row, then "
           "**Open chart** to see it.")

with st.sidebar:
    wl = st.selectbox("Watchlist", list(WATCHLISTS) + ["Custom"])
    default = "\n".join(WATCHLISTS.get(wl, []))
    syms_txt = st.text_area("Symbols (one per line, edit freely)", default, height=220, key=f"wl_{wl}")
    tf = st.selectbox("Timeframe", list(TIMEFRAMES), index=list(TIMEFRAMES).index("Daily"))
    demo = st.toggle("Demo data (offline)", False)
    st.subheader("Filters")
    trend_f = st.selectbox("Trend", ["any", "uptrend only", "downtrend only"])
    near_pct = st.slider("Within X% of a zone", 0.0, 10.0, 0.0, 0.5,
                         help="0 = no filter. Otherwise keep symbols whose nearest support or resistance is this close.")
    setups_only = st.toggle("Only symbols with a graded setup", False)
    min_grade = st.select_slider("Minimum grade", ["C", "B", "A", "A+"], value="C")
    st.caption(DISCLAIMER)

symbols = [s.strip() for s in syms_txt.replace(",", "\n").splitlines() if s.strip()]
GRADE_RANK = {"C": 0, "B": 1, "A": 2, "A+": 3}

if st.button(f"Scan {len(symbols)} symbols", type="primary", disabled=not symbols):
    rows, errors = [], []
    bar = st.progress(0.0)
    for k, sym in enumerate(symbols):
        bar.progress((k + 1) / len(symbols), text=f"{sym} ({k + 1}/{len(symbols)})")
        try:
            df, an = sv.run_analysis(sym, tf, demo, 500, sv.default_swing(tf), 0.5, 4, 3.0, use_htf=False)
        except (DataError, ValueError) as e:
            errors.append(f"{sym}: {e}")
            continue
        sup, res = nearest(an.zones, an.price, "support"), nearest(an.zones, an.price, "resistance")
        best = max(an.setups, key=lambda s: (GRADE_RANK[s.grade], s.time), default=None)
        rows.append({
            "Symbol": sym.upper(), "Price": round(an.price, sv.decimals_for(an.price)), "Chg %": round(an.change_pct, 2),
            "Trend": an.trend_score, "Structure": an.structure, "Regime": an.regime,
            "RSI": round(an.rsi),
            "To support %": None if not sup else round((an.price / sup.high - 1) * 100, 2),
            "Support score": None if not sup else sup.score,
            "To resistance %": None if not res else round((res.low / an.price - 1) * 100, 2),
            "Resistance score": None if not res else res.score,
            "Setup": "" if not best else f"{best.pattern} ({best.side})",
            "Grade": "" if not best else best.grade,
            "R:R": None if not best else best.rr,
        })
    bar.empty()
    st.session_state.scan = pd.DataFrame(rows)
    st.session_state.scan_errors = errors
    st.session_state.scan_tf = tf

res_df = st.session_state.get("scan")
if res_df is not None and not res_df.empty:
    f = res_df.copy()
    if trend_f == "uptrend only":
        f = f[f["Structure"] == "uptrend"]
    elif trend_f == "downtrend only":
        f = f[f["Structure"] == "downtrend"]
    if near_pct > 0:
        f = f[(f["To support %"].fillna(1e9) <= near_pct) | (f["To resistance %"].fillna(1e9) <= near_pct)]
    if setups_only:
        f = f[f["Grade"] != ""]
    if min_grade != "C":
        f = f[f["Grade"].map(lambda g: GRADE_RANK.get(g, -1)) >= GRADE_RANK[min_grade]]
    f = (f.assign(_g=f["Grade"].map(GRADE_RANK).fillna(-1))
          .sort_values(["_g", "Trend"], ascending=[False, False]).drop(columns="_g"))
    st.write(f"**{len(f)}** of {len(res_df)} symbols match · timeframe {st.session_state.scan_tf}")
    ev = st.dataframe(f, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row",
                      column_config={"Trend": st.column_config.ProgressColumn(min_value=-100, max_value=100, format="%+d"),
                                     "Support score": st.column_config.NumberColumn(format="%.0f"),
                                     "Resistance score": st.column_config.NumberColumn(format="%.0f")})
    sel = ev.selection.rows if ev and ev.selection else []
    if sel:
        sym = f.iloc[sel[0]]["Symbol"]
        if st.button(f"Open chart: {sym}"):
            st.session_state.symbol = sym
            st.session_state.tf = st.session_state.scan_tf
            st.switch_page("app.py")
    if st.session_state.get("scan_errors"):
        with st.expander(f"{len(st.session_state.scan_errors)} symbols failed"):
            st.write("\n".join(f"- {e}" for e in st.session_state.scan_errors))
elif res_df is not None:
    st.warning("Nothing could be scanned. Check the symbols or switch on demo data.")
