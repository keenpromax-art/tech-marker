"""Auto Technical Analysis Chart: Streamlit entry point.

Run:  streamlit run app.py
"""
from __future__ import annotations

import datetime as dt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from config import TIMEFRAMES, DEFAULT_TF, QUICK_PICKS, DISCLAIMER
from data import DataError
from levels import nearest, position_size
from chart import build_html
import services as sv

st.set_page_config(page_title="Auto TA Chart", page_icon="📈", layout="wide")

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
ss = st.session_state
ss.setdefault("symbol", "RELIANCE.NS")
ss.setdefault("tf", DEFAULT_TF)

with st.sidebar:
    st.header("📈 Auto TA Chart")
    pick = st.selectbox("Quick pick", ["—"] + list(QUICK_PICKS), index=0)
    if pick != "—" and QUICK_PICKS[pick] != ss.get("_last_pick"):
        ss.symbol = QUICK_PICKS[pick]
        ss._last_pick = QUICK_PICKS[pick]
    symbol = st.text_input("Symbol (Yahoo Finance)", key="symbol",
                           help="NSE: RELIANCE.NS · BSE: RELIANCE.BO · Nifty: ^NSEI · US: AAPL · "
                                "Gold: GC=F · Bitcoin: BTC-USD · Japan: 7203.T")
    tf = st.selectbox("Timeframe", list(TIMEFRAMES), key="tf")

    st.subheader("Layers")
    show = {
        "zones": st.toggle("Support / resistance zones", True),
        "htf_zones": st.toggle("Higher-timeframe zones", True),
        "liquidity": st.toggle("Liquidity pools + sweeps", True),
        "period_levels": st.toggle("Previous day/week/month high-low", True),
        "fib": st.toggle("Auto Fibonacci", True),
        "fib_ext": st.toggle("Fibonacci extensions", False),
        "emas": st.toggle("EMA 20 / 50 / 200", True),
        "structure": st.toggle("HH / HL / LH / LL labels", False),
        "patterns": st.toggle("Candle patterns", True),
        "patterns_at_zones_only": st.toggle("Patterns only at zones", True),
        "volume": st.toggle("Volume", True),
    }

    with st.expander("Detection settings"):
        swing = st.slider("Swing sensitivity (bars each side)", 2, 10, sv.default_swing(tf),
                          help="Higher = fewer, more significant swing points.")
        tol = st.slider("Zone width (× ATR)", 0.2, 1.5, 0.5, 0.05,
                        help="How close swing points must be to count as the same zone.")
        per_side = st.slider("Zones per side", 1, 6, 4)
        fib_th = st.slider("Fib swing size (× ATR)", 1.5, 8.0, 3.0, 0.5,
                           help="Minimum move that counts as a swing for auto-Fibonacci.")
        max_bars = st.slider("Candles to analyse", 150, 2000, 600, 50)

    st.subheader("Live")
    live = st.toggle("Auto-refresh", False)
    every = st.select_slider("Refresh every", [15, 30, 60, 120, 300], value=60, format_func=lambda s: f"{s}s",
                             disabled=not live)
    theme = st.radio("Theme", ["dark", "light"], horizontal=True)
    height = st.slider("Chart height", 400, 1000, 640, 20)
    demo = st.toggle("Demo data (offline)", False, help="Synthetic candles, for testing without internet.")
    st.caption(DISCLAIMER)

# ---------------------------------------------------------------------------
# Main view (re-runs on its own when live refresh is on)
# ---------------------------------------------------------------------------
def fmt(x, d=2):
    return "—" if x is None else f"{x:,.{d}f}"


def main_view():
    try:
        with st.spinner(f"Loading {symbol} · {tf}…"):
            df, an = sv.run_analysis(symbol, tf, demo, max_bars, swing, tol, per_side, fib_th,
                                     use_htf=show["htf_zones"])
    except DataError as e:
        st.error(str(e))
        st.info("Tip: switch on **Demo data** in the sidebar to try the app offline.")
        return
    except ValueError as e:
        st.warning(str(e))
        return

    d = sv.decimals_for(an.price)
    spec = TIMEFRAMES[tf]
    title = f"{symbol.upper()} · {tf}" + (" (demo)" if demo else "")

    # ---- header metrics
    m = st.columns(7)
    m[0].metric("Price", fmt(an.price, d), f"{an.change_pct:+.2f}%")
    m[1].metric("Trend score", f"{an.trend_score:+d}", help="−100 strong downtrend … +100 strong uptrend")
    m[2].metric("Structure", {"uptrend": "Up", "downtrend": "Down", "range / transition": "Range",
                              "unclear": "—"}[an.structure], help=an.structure)
    m[3].metric("Regime", an.regime, f"ADX {an.adx:.0f}", delta_color="off")
    m[4].metric("RSI 14", f"{an.rsi:.0f}")
    m[5].metric("ATR 14", fmt(an.atr, d))
    allz = an.zones + an.htf_zones
    sup, res = nearest(allz, an.price, "support"), nearest(allz, an.price, "resistance")
    m[6].metric("Next S / R %",
                f"{(an.price / sup.high - 1) * 100:.1f} / {(res.low / an.price - 1) * 100:.1f}" if sup and res else
                (f"{(an.price / sup.high - 1) * 100:.1f} / —" if sup else (f"— / {(res.low / an.price - 1) * 100:.1f}" if res else "—")),
                help="% above the nearest support zone / % below the nearest resistance zone")

    opts = dict(show, intraday=spec["intraday"], theme=theme, title=title, decimals=d,
                key=f"{symbol.upper()}|{tf}")
    html = build_html(df, an, opts, height)
    if hasattr(st, "iframe"):                      # Streamlit ≥ 1.5x
        st.iframe(html, height=height + 6)
    else:                                          # older Streamlit
        components.html(html, height=height + 6, scrolling=False)

    last_bar = df.index[-1]
    cap = st.columns([3, 1])
    bar_fmt = "%d %b %Y %H:%M" if spec["intraday"] else "%d %b %Y"
    cap[0].caption(f"Last candle: {last_bar.strftime(bar_fmt)} (exchange time) · fetched "
                   f"{dt.datetime.now():%H:%M:%S} · {len(df)} candles · "
                   + ("live refresh every %ds" % every if live else "live refresh off")
                   + " · Yahoo data can be delayed.")
    cap[1].download_button("⬇️ Snapshot HTML", html.encode(), file_name=f"{symbol.upper().replace('^', '')}_{tf.replace(' ', '')}.html",
                           mime="text/html", use_container_width=True)

    # ---- tabs
    t1, t2, t3, t4, t5 = st.tabs(["🎯 Setups", "📊 Zones", "💧 Liquidity", "🌀 Fibonacci", "🧮 Trade planner"])

    with t1:
        if an.setups:
            rows = [{"Time": s.time, "Pattern": s.pattern, "Side": s.side, "Grade": s.grade,
                     "Entry": round(s.entry, d), "Stop": round(s.stop, d),
                     "Target": None if s.target is None else round(s.target, d), "R:R": s.rr,
                     "Why": "; ".join(s.reasons)} for s in reversed(an.setups)]
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                         column_config={"Time": st.column_config.DatetimeColumn(format="DD MMM YY HH:mm")})
            st.caption("Grades follow the checklist: A+/A = with trend, right zone, R:R ≥ 2; B = counter-trend; "
                       "C = poor location or R:R < 2. Entry = break of the signal candle; stop beyond it.")
        else:
            st.info("No candle pattern at a zone in the last 15 candles. No setup is a valid answer.")
        recent = [p for p in an.patterns if p.at_zone or not show["patterns_at_zones_only"]][-12:]
        if recent:
            with st.expander("Recent candle patterns"):
                st.dataframe(pd.DataFrame([{"Time": p.time, "Pattern": p.name, "Bias": p.bias,
                                            "At zone": p.at_zone, "Zone": p.zone_role} for p in reversed(recent)]),
                             hide_index=True, use_container_width=True)

    with t2:
        rows = []
        for z in sorted(allz, key=lambda z: -z.mid):
            dist = (z.mid / an.price - 1) * 100
            rows.append({"Zone": f"{fmt(z.low, d)} – {fmt(z.high, d)}", "Role": z.role,
                         "Timeframe": "higher" if z.htf else "chart", "Score": z.score,
                         "Touches": z.touches, "Distance %": round(dist, 2),
                         "Flipped": "yes" if z.flipped else "", "HTF confluence": "★" if z.confluence else ""})
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                         column_config={"Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f")})
        st.caption("Score (0–100) = touches 40% + reaction size 30% + recency 20% + volume 10%, "
                   "+10 when a higher-timeframe zone overlaps (★). ⇄ = old resistance now support or vice versa.")

    with t3:
        rows = [{"Level": fmt(L.price, d), "Side": L.side, "Type": L.kind, "Status": L.status,
                 "Event": L.event_time, "Distance %": round((L.price / an.price - 1) * 100, 2)}
                for L in sorted(an.liquidity, key=lambda L: -L.price)]
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
        st.caption("BSL = buy-side liquidity (stops above equal highs / prior highs). SSL = sell-side "
                   "liquidity below lows. **Swept** = wick went through and closed back (stop hunt). "
                   "**Taken** = closed beyond the level.")

    with t4:
        if an.fib:
            f = an.fib
            st.write(f"Last swing: **{fmt(f.start_price, d)} → {fmt(f.end_price, d)}** "
                     f"({f.start_time:%d %b %Y} → {f.end_time:%d %b %Y}), direction **{f.direction}**.")
            st.dataframe(pd.DataFrame([{"Level": k, "Price": fmt(v, d),
                                        "Distance %": round((v / an.price - 1) * 100, 2)} for k, v in f.levels.items()]),
                         hide_index=True, use_container_width=True)
            st.caption("Shaded band on the chart = 50–61.8% 'golden pocket'. Strongest when it overlaps a zone.")
        else:
            st.info("No swing large enough yet. Lower 'Fib swing size' in Detection settings.")

    with t5:
        c = st.columns(4)
        capital = c[0].number_input("Capital", 1000.0, 1e10, 500000.0, 10000.0)
        risk = c[1].number_input("Risk per trade %", 0.1, 5.0, 1.0, 0.1)
        side = c[2].radio("Side", ["long", "short"], horizontal=True)
        lot = c[3].number_input("Lot size", 1, 100000, 1, help="1 for shares; exchange lot size for futures")
        # Default stop: just beyond the nearest zone on the wrong side, but never more
        # than 3 ATR away (a far-away zone would make the stop unrealistically wide).
        far = 3 * an.atr
        if side == "long":
            s_def = sup.low - 0.1 * an.atr if sup and an.price - sup.low <= far else an.price - 1.5 * an.atr
            t_def = res.low if res else an.price + 3 * abs(an.price - s_def)
        else:
            s_def = res.high + 0.1 * an.atr if res and res.high - an.price <= far else an.price + 1.5 * an.atr
            t_def = sup.high if sup else an.price - 3 * abs(an.price - s_def)
        c2 = st.columns(3)
        entry = c2[0].number_input("Entry", value=round(an.price, d), format=f"%.{d}f")
        stop = c2[1].number_input("Stop-loss", value=round(s_def, d), format=f"%.{d}f",
                                  help="Default: just beyond the nearest zone on the wrong side")
        target = c2[2].number_input("Target", value=round(t_def, d), format=f"%.{d}f",
                                    help="Default: the next zone in the trade's direction")
        bad = (side == "long" and not (stop < entry < target)) or (side == "short" and not (target < entry < stop))
        if bad:
            st.error("For a long: stop < entry < target. For a short: target < entry < stop.")
        else:
            ps = position_size(capital, risk, entry, stop, lot)
            rr = abs(target - entry) / abs(entry - stop)
            r = st.columns(5)
            r[0].metric("Quantity", f"{ps['qty']:,}")
            r[1].metric("Max loss", fmt(ps.get("actual_risk", 0)))
            r[2].metric("Potential gain", fmt(ps["qty"] * abs(target - entry)))
            r[3].metric("Reward : risk", f"{rr:.2f}")
            r[4].metric("Position value", fmt(ps["position_value"]))
            if ps["qty"] == 0:
                st.warning("Your risk budget is smaller than one unit/lot at this stop. Skip, or use a smaller instrument.")
            elif rr < 2:
                st.warning("R:R is below 2:1, which the checklist says to skip.")
            else:
                st.success("Passes the R:R and sizing rules. Check trend, level and confirmation before acting.")
            st.caption("Before costs: spread, brokerage, taxes and slippage reduce real R:R, especially on short timeframes.")


view = st.fragment(run_every=every if live else None)(main_view)
view()
