"""Shared page styling: dark dashboard look (rounded cards, muted chrome)."""
from __future__ import annotations

import streamlit as st

CSS = """<style>
:root { --bg:#0e1117; --panel:#151b24; --panel2:#1b2330; --border:#232c3a; --fg:#e6edf3; --muted:#8b949e; }
.stApp { background: var(--bg); color: var(--fg); }
header[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 4rem; max-width: 1500px; }
[data-testid="stSidebar"] { background: #0b0f15; border-right: 1px solid var(--border); }

/* KPI cards */
[data-testid="stMetric"] {
  background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
  padding: 14px 16px 12px; min-height: 96px;
}
[data-testid="stMetricLabel"] p { font-size: 11px !important; text-transform: uppercase;
  letter-spacing: .06em; color: var(--muted); }
[data-testid="stMetricValue"] { font-size: 24px; font-weight: 600; color: var(--fg); }
[data-testid="stMetricDelta"] { font-size: 12px; }

/* page header */
.dash-head { display:flex; align-items:flex-end; justify-content:space-between; gap:16px; margin: 2px 0 14px; }
.dash-title { font-size: 28px; font-weight: 600; color: var(--fg); line-height: 1.1; }
.dash-sub { font-size: 13px; color: var(--muted); margin-top: 4px; }
.dash-chips { display:flex; gap:8px; flex-wrap:wrap; justify-content:flex-end; }
.chip { font-size: 12px; color: var(--muted); background: var(--panel); border: 1px solid var(--border);
  border-radius: 999px; padding: 4px 10px; }

/* plain-English summary card */
.sum-card { background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
  padding: 14px 18px; margin: 4px 0 14px; }
.sum-card.bullish { border-left: 3px solid #26a69a; }
.sum-card.bearish { border-left: 3px solid #ef5350; }
.sum-card.neutral { border-left: 3px solid #3b82f6; }
.sum-head { font-size: 14px; font-weight: 600; color: var(--fg); margin-bottom: 6px; }
.sum-card ul { margin: 0; padding-left: 18px; }
.sum-card li { font-size: 13px; color: #b6c2cf; margin: 2px 0; line-height: 1.45; }

/* tabs */
.stTabs [data-baseweb="tab-list"] { gap: 4px; border-bottom: 1px solid var(--border); }
.stTabs [data-baseweb="tab"] { padding: 8px 14px; height: auto; border-radius: 8px 8px 0 0; }
.stTabs [aria-selected="true"] { background: var(--panel2); color: var(--fg); }

/* containers, buttons, tables */
.stButton > button[kind="primary"] { border-radius: 10px; }
[data-testid="stExpander"] { border: 1px solid var(--border); border-radius: 12px; background: var(--panel); }
[data-testid="stDataFrame"] { border: 1px solid var(--border); border-radius: 12px; }
iframe { border-radius: 14px; border: 1px solid var(--border) !important; }
</style>"""


def setup() -> None:
    st.html(CSS)
