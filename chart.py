"""Builds a self-contained HTML page (TradingView Lightweight Charts, bundled
locally) showing candles plus every computed level. Used both inside Streamlit
and for the downloadable snapshot."""
from __future__ import annotations

import html
import json
from pathlib import Path
import numpy as np
import pandas as pd

from levels import Analysis

_LIB = (Path(__file__).parent / "assets" / "lightweight-charts.standalone.production.js").read_text()


def _t(ts) -> int:
    # Naive timestamps are exchange-local wall-clock time; treating them as UTC
    # makes the chart axis show local exchange time.
    return int(pd.Timestamp(ts).timestamp())


def build_payload(df: pd.DataFrame, an: Analysis, opts: dict) -> dict:
    pos = {t: i for i, t in enumerate(df.index)}
    times = [_t(t) for t in df.index]
    up, dn = "#26a69a", "#ef5350"
    candles = [{"time": times[i], "open": round(r.Open, 6), "high": round(r.High, 6),
                "low": round(r.Low, 6), "close": round(r.Close, 6)}
               for i, r in enumerate(df.itertuples())]
    volume = [{"time": times[i], "value": float(r.Volume),
               "color": (up if r.Close >= r.Open else dn) + "66"} for i, r in enumerate(df.itertuples())]

    def idx_of(ts):
        if ts in pos:
            return pos[ts]
        return int(np.searchsorted(df.index.values, pd.Timestamp(ts).to_datetime64()))

    zones = []
    if opts.get("zones"):
        for z in an.zones:
            zones.append({"low": z.low, "high": z.high, "start": idx_of(z.start_time), "role": z.role,
                          "score": z.score, "touches": z.touches, "htf": False,
                          "flipped": z.flipped, "confluence": z.confluence})
    if opts.get("htf_zones"):
        price = an.price
        sup = sorted([z for z in an.htf_zones if z.role == "support"], key=lambda z: price - z.high)[:2]
        res = sorted([z for z in an.htf_zones if z.role == "resistance"], key=lambda z: z.low - price)[:2]
        for z in sup + res:
            # HTF zone starts may predate the visible LTF data; clamp to the first bar
            zones.append({"low": z.low, "high": z.high, "start": max(0, idx_of(z.start_time)),
                          "role": z.role, "score": z.score, "touches": z.touches, "htf": True,
                          "flipped": z.flipped, "confluence": False})

    liq = []
    for L in an.liquidity:
        is_period = L.kind.startswith("prev")
        if (is_period and not opts.get("period_levels")) or (not is_period and not opts.get("liquidity")):
            continue
        if L.status == "taken" and not is_period:
            continue
        liq.append({"price": L.price, "side": L.side, "kind": L.kind, "status": L.status,
                    "period": is_period})

    fib = None
    if opts.get("fib") and an.fib:
        f = an.fib
        fib = {"start": idx_of(f.start_time), "end": idx_of(f.end_time), "direction": f.direction,
               "levels": f.levels, "show_ext": bool(opts.get("fib_ext"))}

    markers = []
    if opts.get("structure"):
        for s in an.swings[-24:]:
            if not s.label:
                continue
            markers.append({"time": _t(s.time), "position": "aboveBar" if s.kind == "high" else "belowBar",
                            "color": "#9ca3af", "shape": "circle", "size": 0, "text": s.label})
    if opts.get("patterns"):
        last_i = len(df) - 1
        for p in an.patterns:
            if p.i < last_i - 40:
                continue
            if opts.get("patterns_at_zones_only", True) and not p.at_zone:
                continue
            if p.bias == "neutral":
                continue
            bull = p.bias == "bullish"
            markers.append({"time": _t(p.time), "position": "belowBar" if bull else "aboveBar",
                            "color": "#22c55e" if bull else "#f43f5e",
                            "shape": "arrowUp" if bull else "arrowDown", "text": p.name})
    if opts.get("liquidity") or opts.get("period_levels"):
        for L in an.liquidity:
            if L.status == "swept" and L.event_time is not None:
                bsl = L.side == "BSL"
                markers.append({"time": _t(L.event_time), "position": "aboveBar" if bsl else "belowBar",
                                "color": "#f59e0b", "shape": "square",
                                "text": "sweep " + ("BSL" if bsl else "SSL")})
    markers.sort(key=lambda m: m["time"])

    emas = {}
    if opts.get("emas"):
        for n, s in an.ema.items():
            if len(df) >= n:
                emas[str(n)] = [{"time": times[i], "value": round(float(v), 6)} for i, v in enumerate(s.to_numpy())]

    return {"candles": candles, "volume": volume if opts.get("volume", True) else [],
            "zones": zones, "liq": liq, "fib": fib, "markers": markers, "emas": emas,
            "intraday": bool(opts.get("intraday")), "theme": opts.get("theme", "dark"),
            "key": opts.get("key", "chart"), "title": opts.get("title", ""), "decimals": opts.get("decimals", 2)}


TEMPLATE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>__TITLE__</title>
<style>
 html,body{margin:0;padding:0;height:100%;background:var(--bg);font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif}
 #wrap{position:relative;width:100%;height:__HEIGHT__px}
 #chart{position:absolute;inset:0}
 #ov{position:absolute;inset:0;pointer-events:none;z-index:3}
 #legend{position:absolute;left:10px;top:8px;z-index:4;font-size:12px;color:var(--fg);pointer-events:none;line-height:1.5}
 #legend b{font-size:13px}
 .k{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 3px 0 8px;vertical-align:middle}
</style></head>
<body>
<div id="wrap"><div id="chart"></div><canvas id="ov"></canvas><div id="legend"></div></div>
<script>__LIB__</script>
<script>
const D = __DATA__;
const dark = D.theme === 'dark';
document.documentElement.style.setProperty('--bg', dark ? '#131722' : '#ffffff');
document.documentElement.style.setProperty('--fg', dark ? '#d1d4dc' : '#1f2937');
const C = {
  sup: [38,166,154], res: [239,83,80], at: [245,158,11], htf: [129,140,248],
  bsl: '#f59e0b', ssl: '#38bdf8', swept: '#9ca3af', fib: dark ? '#c4b5fd' : '#7c3aed',
  period: dark ? '#e5e7eb' : '#374151'
};
const el = document.getElementById('chart');
const chart = LightweightCharts.createChart(el, {
  autoSize: true,
  layout: { background: { type: 'solid', color: dark ? '#131722' : '#ffffff' }, textColor: dark ? '#d1d4dc' : '#1f2937' },
  grid: { vertLines: { color: dark ? '#1e222d' : '#f1f5f9' }, horzLines: { color: dark ? '#1e222d' : '#f1f5f9' } },
  rightPriceScale: { borderColor: dark ? '#2a2e39' : '#e5e7eb', scaleMargins: { top: 0.08, bottom: 0.22 } },
  timeScale: { borderColor: dark ? '#2a2e39' : '#e5e7eb', timeVisible: D.intraday, secondsVisible: false, rightOffset: 8 },
  crosshair: { mode: 0 },
  localization: { priceFormatter: p => p.toLocaleString(undefined, {minimumFractionDigits: D.decimals, maximumFractionDigits: D.decimals}) },
});
const series = chart.addCandlestickSeries({ upColor: '#26a69a', downColor: '#ef5350', borderVisible: false,
  wickUpColor: '#26a69a', wickDownColor: '#ef5350',
  priceFormat: { type: 'price', precision: D.decimals, minMove: Math.pow(10, -D.decimals) } });
series.setData(D.candles);
if (D.volume.length) {
  const v = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
  v.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  v.setData(D.volume);
}
const emaCol = { '20': '#3b82f6', '50': '#f97316', '200': '#e11d48' };
for (const [n, pts] of Object.entries(D.emas)) {
  const s = chart.addLineSeries({ color: emaCol[n] || '#888', lineWidth: n === '200' ? 2 : 1,
    priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, title: 'EMA ' + n });
  s.setData(pts);
}
// Liquidity & period levels as price lines
for (const L of D.liq) {
  const swept = L.status === 'swept';
  const col = L.period ? C.period : (swept ? C.swept : (L.side === 'BSL' ? C.bsl : C.ssl));
  const short = L.period ? L.kind.replace('prev ', 'P').replace(' high', 'H').replace(' low', 'L').replace('day', 'D').replace('week', 'W').replace('month', 'M')
                         : (L.side + ' ' + (L.kind.includes('high') ? 'EQH' : 'EQL'));
  series.createPriceLine({ price: L.price, color: col, lineWidth: 1, lineStyle: swept ? 1 : 2,
    axisLabelVisible: !swept, title: short + (swept ? ' (swept)' : '') });
}
// Fibonacci price lines
if (D.fib) {
  for (const [lab, p] of Object.entries(D.fib.levels)) {
    const ext = lab.includes('ext');
    if (ext && !D.fib.show_ext) continue;
    const key = ['38.2%', '50.0%', '61.8%'].includes(lab);
    series.createPriceLine({ price: p, color: C.fib, lineWidth: 1, lineStyle: key ? 0 : 3,
      axisLabelVisible: key, title: 'Fib ' + lab.replace(' ext', 'x') });
  }
}
if (D.markers.length) series.setMarkers(D.markers);

// ---------- overlay: zones & golden pocket ----------
const ov = document.getElementById('ov');
const ctx = ov.getContext('2d');
function rgba(c, a) { return `rgba(${c[0]},${c[1]},${c[2]},${a})`; }
function draw() {
  const dpr = window.devicePixelRatio || 1;
  const w = el.clientWidth, h = el.clientHeight;
  if (ov.width !== w * dpr || ov.height !== h * dpr) { ov.width = w * dpr; ov.height = h * dpr; ov.style.width = w + 'px'; ov.style.height = h + 'px'; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const ts = chart.timeScale();
  const paneW = ts.width();
  ctx.save(); ctx.beginPath(); ctx.rect(0, 0, paneW, h); ctx.clip();
  ctx.font = '11px -apple-system,Segoe UI,Roboto,Arial';
  for (const z of D.zones) {
    const y1 = series.priceToCoordinate(z.high), y2 = series.priceToCoordinate(z.low);
    if (y1 === null || y2 === null) continue;
    let x1 = ts.logicalToCoordinate(z.start); if (x1 === null) x1 = 0;
    x1 = Math.max(x1, 0);
    const base = z.htf ? C.htf : (z.role === 'support' ? C.sup : z.role === 'resistance' ? C.res : C.at);
    const alpha = 0.07 + 0.18 * Math.min(1, z.score / 100);
    const top = Math.min(y1, y2), hh = Math.max(2, Math.abs(y2 - y1));
    ctx.fillStyle = rgba(base, alpha);
    ctx.fillRect(x1, top, paneW - x1, hh);
    ctx.strokeStyle = rgba(base, 0.75); ctx.lineWidth = z.htf ? 1.2 : 1;
    ctx.setLineDash(z.htf ? [6, 4] : []);
    ctx.strokeRect(x1 + 0.5, top + 0.5, paneW - x1 - 1, hh);
    ctx.setLineDash([]);
    const tag = (z.htf ? 'HTF ' : '') + (z.role === 'support' ? 'S' : z.role === 'resistance' ? 'R' : 'Zone') +
      ' · ' + Math.round(z.score) + (z.confluence ? ' ★' : '') + (z.flipped ? ' ⇄' : '');
    ctx.fillStyle = rgba(base, 1);
    ctx.fillText(tag, Math.min(Math.max(x1 + 4, 4), paneW - 90), top - 3 > 10 ? top - 3 : top + 12);
  }
  if (D.fib) {
    const lv = D.fib.levels;
    const a = series.priceToCoordinate(lv['50.0%']), b = series.priceToCoordinate(lv['61.8%']);
    let x = ts.logicalToCoordinate(D.fib.start); if (x === null) x = 0;
    let xe = ts.logicalToCoordinate(D.fib.end);
    if (a !== null && b !== null) {
      ctx.fillStyle = dark ? 'rgba(196,181,253,0.12)' : 'rgba(124,58,237,0.10)';
      ctx.fillRect(Math.max(0, x), Math.min(a, b), paneW - Math.max(0, x), Math.abs(b - a));
    }
    const ys = series.priceToCoordinate(D.candles[D.fib.start] ? (D.fib.direction === 'up' ? D.candles[D.fib.start].low : D.candles[D.fib.start].high) : 0);
    const ye = series.priceToCoordinate(lv['0.0%']);
    if (ys !== null && ye !== null && xe !== null) {
      ctx.strokeStyle = C.fib; ctx.setLineDash([4, 4]); ctx.beginPath();
      ctx.moveTo(x, ys); ctx.lineTo(xe, ye); ctx.stroke(); ctx.setLineDash([]);
    }
  }
  ctx.restore();
}
(function loop() { draw(); requestAnimationFrame(loop); })();

// ---------- legend ----------
const lg = document.getElementById('legend');
const fmt = p => p == null ? '' : p.toLocaleString(undefined, {minimumFractionDigits: D.decimals, maximumFractionDigits: D.decimals});
function legend(c) {
  if (!c) c = D.candles[D.candles.length - 1];
  const ch = c.close - c.open, col = ch >= 0 ? '#26a69a' : '#ef5350';
  lg.innerHTML = `<b>${D.title}</b><br>O <span style="color:${col}">${fmt(c.open)}</span> H <span style="color:${col}">${fmt(c.high)}</span> L <span style="color:${col}">${fmt(c.low)}</span> C <span style="color:${col}">${fmt(c.close)}</span>` +
    `<br><span class="k" style="background:${rgba(C.sup,.6)}"></span>support<span class="k" style="background:${rgba(C.res,.6)}"></span>resistance<span class="k" style="background:${rgba(C.htf,.6)}"></span>higher TF<span class="k" style="background:${C.bsl}"></span>BSL<span class="k" style="background:${C.ssl}"></span>SSL  ★ confluence ⇄ flipped`;
}
legend();
chart.subscribeCrosshairMove(p => { const d = p && p.seriesData ? p.seriesData.get(series) : null; legend(d); });

// ---------- keep zoom across live refreshes ----------
const n = D.candles.length, KEY = 'tachart:' + D.key;
let restored = false;
try {
  const s = JSON.parse(localStorage.getItem(KEY) || 'null');
  if (s && s.n) {
    const off = s.to >= s.n - 3 ? n - s.n : 0;     // was following the latest bar → keep following
    chart.timeScale().setVisibleLogicalRange({ from: s.from + off, to: s.to + off });
    restored = true;
  }
} catch (e) {}
if (!restored) chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 160), to: n + 6 });
chart.timeScale().subscribeVisibleLogicalRangeChange(r => {
  if (!r) return;
  try { localStorage.setItem(KEY, JSON.stringify({ from: r.from, to: r.to, n })); } catch (e) {}
});
</script></body></html>"""


def build_html(df: pd.DataFrame, an: Analysis, opts: dict, height: int = 640) -> str:
    payload = build_payload(df, an, opts)
    payload["title"] = html.escape(payload["title"] or "")
    data_js = json.dumps(payload, default=float).replace("</", "<\\/")   # can't close the <script> early
    return (TEMPLATE.replace("__LIB__", _LIB)
            .replace("__DATA__", data_js)
            .replace("__HEIGHT__", str(int(height)))
            .replace("__TITLE__", payload["title"] or "Chart"))
