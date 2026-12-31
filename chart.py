"""Builds a self-contained HTML page (TradingView Lightweight Charts, bundled
locally) showing candles plus every computed level. Used both inside Streamlit
and for the downloadable snapshot."""
from __future__ import annotations

import html
import json
from pathlib import Path
import numpy as np
import pandas as pd

from levels import Analysis, nearest, volume_profile, vwap, fair_value_gaps, order_blocks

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
               "color": (up if r.Close >= r.Open else dn) + "8c"} for i, r in enumerate(df.itertuples())]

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
                    "period": is_period, "count": L.count,
                    "touches": [idx_of(t) for t in L.touch_times]})

    fib = None
    if opts.get("fib") and an.fib:
        f = an.fib
        fib = {"start": idx_of(f.start_time), "end": idx_of(f.end_time), "direction": f.direction,
               "levels": f.levels, "show_ext": bool(opts.get("fib_ext"))}

    areas, plan, signals = [], None, []
    if opts.get("buy_sell"):
        shown_zones = (an.zones if opts.get("zones") else []) + (an.htf_zones if opts.get("htf_zones") else [])
        for role, side, against in (("support", "buy", "downtrend"), ("resistance", "sell", "uptrend")):
            z = nearest(shown_zones or an.zones + an.htf_zones, an.price, role)
            if z:
                areas.append({"side": side, "low": z.low, "high": z.high,
                              "against_trend": an.structure == against})
        signals = [s for s in an.setups if s.grade != "C" or opts.get("buy_sell_weak")]
        live = [s for s in signals if s.status in ("waiting", "open")]
        if live:
            s = live[-1]
            plan = {"start": idx_of(s.time), "side": s.side, "entry": s.entry, "stop": s.stop, "target": s.target}
    signal_times = {s.time for s in signals}

    markers = []
    for s in signals:
        buy = s.side == "long"
        done = s.status not in ("waiting", "open")       # finished: small grey arrow, details in the Setups tab
        markers.append({"time": _t(s.time), "position": "belowBar" if buy else "aboveBar",
                        "color": "#9ca3af" if done else "#22c55e" if buy else "#f43f5e",
                        "shape": "arrowUp" if buy else "arrowDown", "size": 1 if done else 2,
                        "kind": "signal",
                        "text": "" if done else f"{'BUY' if buy else 'SELL'} {s.grade} ({s.status})"})
    if opts.get("structure"):
        for s in an.swings[-10:]:
            if not s.label:
                continue
            markers.append({"time": _t(s.time), "position": "aboveBar" if s.kind == "high" else "belowBar",
                            "color": "#9ca3af", "shape": "circle", "size": 0, "kind": "structure", "text": s.label})
    if opts.get("patterns"):
        last_i = len(df) - 1
        for p in an.patterns:
            if p.i < last_i - 25 or len([m for m in markers if m["kind"] == "pattern"]) >= 3:
                continue
            if opts.get("patterns_at_zones_only", True) and not p.at_zone:
                continue
            if p.bias == "neutral" or p.time in signal_times:    # already marked as BUY / SELL
                continue
            bull = p.bias == "bullish"
            markers.append({"time": _t(p.time), "position": "belowBar" if bull else "aboveBar",
                            "color": "#22c55e" if bull else "#f43f5e", "kind": "pattern",
                            "shape": "arrowUp" if bull else "arrowDown", "size": 1, "text": p.name})
    if opts.get("liquidity") or opts.get("period_levels"):
        for L in an.liquidity:
            if L.status == "swept" and L.event_time is not None:
                bsl = L.side == "BSL"
                markers.append({"time": _t(L.event_time), "position": "aboveBar" if bsl else "belowBar",
                                "color": "#f59e0b", "shape": "square", "size": 1, "kind": "sweep",
                                "text": "sweep " + ("BSL" if bsl else "SSL")})
    markers.sort(key=lambda m: m["time"])

    emas = {}
    if opts.get("emas"):
        for n, s in an.ema.items():
            if len(df) >= n:
                emas[str(n)] = [{"time": times[i], "value": round(float(v), 6)} for i, v in enumerate(s.to_numpy())]

    vp, vwap_pts, fvgs, obs = None, [], [], []
    if opts.get("volume_profile"):
        vp = volume_profile(df)
    if opts.get("vwap"):
        vs = vwap(df, intraday=bool(opts.get("intraday")))
        vwap_pts = [{"time": times[i], "value": round(float(v), 6)} for i, v in enumerate(vs.to_numpy())]
    if opts.get("fvg_ob"):
        for g in fair_value_gaps(df):
            if not g.filled:
                fvgs.append({"low": g.low, "high": g.high, "start": g.i, "side": g.side})
        for b in order_blocks(df, an.swings):
            if not b.broken:
                obs.append({"low": b.low, "high": b.high, "start": b.i, "side": b.side})

    return {"candles": candles, "volume": volume if opts.get("volume", True) else [],
            "zones": zones, "liq": liq, "fib": fib, "markers": markers, "emas": emas,
            "areas": areas, "plan": plan, "vp": vp, "vwap": vwap_pts, "fvgs": fvgs, "obs": obs,
            "intraday": bool(opts.get("intraday")), "theme": opts.get("theme", "dark"),
            "key": opts.get("key", "chart"), "title": opts.get("title", ""), "decimals": opts.get("decimals", 2)}


TEMPLATE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>__TITLE__</title>
<style>
 html,body{margin:0;padding:0;height:100%;background:var(--bg);font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif}
 #wrap{position:relative;width:100%;height:__HEIGHT__px}
 #chart{position:absolute;inset:0}
 #ov{position:absolute;inset:0;pointer-events:none;z-index:3}
 #legend{position:absolute;left:12px;top:10px;z-index:4;font-size:11px;color:var(--muted);pointer-events:none;line-height:1.5;
   background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:6px 10px;box-shadow:0 1px 3px rgba(0,0,0,.25)}
 #legend b{color:var(--fg);font-size:12px}
 .k{display:inline-block;width:8px;height:8px;border-radius:2px;margin:0 3px 0 6px;vertical-align:middle}
</style></head>
<body>
<div id="wrap"><div id="chart"></div><canvas id="ov"></canvas><div id="legend"></div></div>
<script>__LIB__</script>
<script>
const D = __DATA__;
const dark = D.theme === 'dark';
const root = document.documentElement.style;
root.setProperty('--bg', dark ? '#0e1117' : '#ffffff');
root.setProperty('--panel', dark ? '#171a20' : '#f8fafc');
root.setProperty('--border', dark ? '#3f3f46' : '#e5e7eb');
root.setProperty('--fg', dark ? '#f1f5f9' : '#1e293b');
root.setProperty('--muted', dark ? '#64748b' : '#64748b');
const C = {
  sup: [38,166,154], res: [239,83,80], htf: [129,140,248],
  bsl: '#f59e0b', ssl: '#38bdf8', swept: '#64748b',
  fib: dark ? 'rgba(167,139,250,0.55)' : 'rgba(124,58,237,0.55)',
  period: dark ? '#64748b' : '#9ca3af',
  vwap: dark ? '#eab308' : '#b45309',
  fvgBull: [38,166,154], fvgBear: [239,83,80],
  obBull: [56,189,248], obBear: [245,158,11],
  vp: [96,165,250], vpDim: [100,116,139]
};
const el = document.getElementById('chart');
const fmt = p => p == null ? '' : p.toLocaleString(undefined, {minimumFractionDigits: D.decimals, maximumFractionDigits: D.decimals});
const chart = LightweightCharts.createChart(el, {
  autoSize: true,
  layout: { background: { type: 'solid', color: dark ? '#0e1117' : '#ffffff' }, textColor: dark ? '#8b949e' : '#57606a', fontSize: 11 },
  grid: { vertLines: { color: dark ? '#1a1f29' : '#f1f5f9' }, horzLines: { color: dark ? '#1a1f29' : '#f1f5f9' } },
  rightPriceScale: { borderColor: dark ? '#262730' : '#e5e7eb', scaleMargins: { top: 0.08, bottom: 0.22 } },
  timeScale: { borderColor: dark ? '#262730' : '#e5e7eb', timeVisible: D.intraday, secondsVisible: false, rightOffset: 6 },
  crosshair: { mode: 0,
    vertLine: { color: dark ? '#8b949e' : '#57606a', width: 1, style: 2, labelBackgroundColor: dark ? '#262730' : '#d0d7de' },
    horzLine: { color: dark ? '#8b949e' : '#57606a', width: 1, style: 2, labelBackgroundColor: dark ? '#262730' : '#d0d7de' } },
  localization: { priceFormatter: p => p.toLocaleString(undefined, {minimumFractionDigits: D.decimals, maximumFractionDigits: D.decimals}) },
});
const series = chart.addCandlestickSeries({ upColor: '#26a69a', downColor: '#ef5350', borderVisible: false,
  wickUpColor: '#26a69a', wickDownColor: '#ef5350',
  priceFormat: { type: 'price', precision: D.decimals, minMove: Math.pow(10, -D.decimals) } });
series.setData(D.candles);
if (D.volume.length) {
  const v = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
  v.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  v.setData(D.volume);
}
const emaCol = { '20': '#5b9bff', '50': '#f59e0b', '200': '#f43f5e' };
for (const [n, pts] of Object.entries(D.emas)) {
  const s = chart.addLineSeries({ color: emaCol[n] || '#888', lineWidth: 1,
    priceLineVisible: false, lastValueVisible: n === '50', crosshairMarkerVisible: false, title: 'EMA ' + n });
  s.setData(pts);
}
if (D.vwap.length) {
  const s = chart.addLineSeries({ color: C.vwap, lineWidth: 1, lineStyle: 2,
    priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, title: 'VWAP' });
  s.setData(D.vwap);
}
// Levels as thin price lines: labels only for liquidity & period levels (fibs stay unlabelled
// and dotted, so the price axis never stacks up).
const lines = [];
for (const L of D.liq) {
  const swept = L.status === 'swept';
  const short = L.period ? L.kind.replace('prev ', 'P').replace(' high', 'H').replace(' low', 'L').replace('day', 'D').replace('week', 'W').replace('month', 'M')
                         : (L.side + ' ' + (L.kind.includes('high') ? 'EQH' : 'EQL'));
  lines.push({ price: L.price, color: swept ? C.swept : (L.period ? C.period : (L.side === 'BSL' ? C.bsl : C.ssl)),
               style: swept ? 1 : 2, label: !swept, short: short + (swept ? ' (swept)' : '') });
}
if (D.fib) {
  for (const [lab, p] of Object.entries(D.fib.levels)) {
    if (lab.includes('ext') && !D.fib.show_ext) continue;
    lines.push({ price: p, color: C.fib, style: 1, label: false });
  }
}
for (const l of lines) series.createPriceLine({ price: l.price, color: l.color, lineWidth: 1,
  lineStyle: l.style, axisLabelVisible: l.label, title: l.label ? l.short : '' });
if (D.markers.length) series.setMarkers(D.markers.map(m => ({ ...m, text: m.text ? m.text.replace(/\s*\([^)]*\)$/, '') : '' })));

// ---------- overlay: zones, golden pocket, plan, area tags ----------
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
  drawFvgOb(ts, paneW);
  drawVolumeProfile(paneW);
  for (const z of D.zones) {
    const y1 = series.priceToCoordinate(z.high), y2 = series.priceToCoordinate(z.low);
    if (y1 === null || y2 === null) continue;
    let x1 = ts.logicalToCoordinate(z.start); if (x1 === null) x1 = 0;
    x1 = Math.max(x1, 0);
    const base = z.htf ? C.htf : (z.role === 'support' ? C.sup : z.role === 'resistance' ? C.res : C.sup);
    const alpha = z.htf ? 0.07 : 0.08 + 0.12 * Math.min(1, z.score / 100);
    const top = Math.min(y1, y2), hh = Math.max(3, Math.abs(y2 - y1));
    ctx.fillStyle = rgba(base, alpha);
    ctx.fillRect(x1, top, paneW - x1, hh);
    ctx.strokeStyle = rgba(base, z.htf ? 0.35 : 0.40); ctx.lineWidth = z.htf ? 1.5 : 1.2;
    ctx.setLineDash(z.htf ? [5, 4] : [4, 4]);
    ctx.strokeRect(x1 + 0.5, top + 0.5, paneW - x1 - 1, hh);
    ctx.setLineDash([]);
  }
  if (D.fib) {
    const lv = D.fib.levels;
    const a = series.priceToCoordinate(lv['50.0%']), b = series.priceToCoordinate(lv['61.8%']);
    let x = ts.logicalToCoordinate(D.fib.start); if (x === null) x = 0;
    if (a !== null && b !== null) {
      ctx.fillStyle = dark ? 'rgba(167,139,250,0.07)' : 'rgba(124,58,237,0.06)';
      ctx.fillRect(Math.max(0, x), Math.min(a, b), paneW - Math.max(0, x), Math.abs(b - a));
    }
  }
  drawLiquidity(ts, paneW);
  drawPlan(ts, paneW);
  drawAreas(paneW, h - ts.height());
  ctx.restore();
}
// Fair value gaps & order blocks: soft bands starting at the candle that formed them
function drawFvgOb(ts, paneW) {
  const bands = [];
  for (const g of D.fvgs) bands.push({ ...g, base: g.side === 'bullish' ? C.fvgBull : C.fvgBear, kind: 'FVG' });
  for (const b of D.obs) bands.push({ ...b, base: b.side === 'bullish' ? C.obBull : C.obBear, kind: 'OB' });
  for (const b of bands) {
    const y1 = series.priceToCoordinate(b.high), y2 = series.priceToCoordinate(b.low);
    if (y1 === null || y2 === null) continue;
    let x = ts.logicalToCoordinate(b.start); if (x === null) x = 0;
    x = Math.max(x, 0);
    const top = Math.min(y1, y2), hh = Math.max(2, Math.abs(y2 - y1));
    ctx.fillStyle = rgba(b.base, b.kind === 'FVG' ? 0.07 : 0.08);
    ctx.fillRect(x, top, paneW - x, hh);
    ctx.strokeStyle = rgba(b.base, 0.30); ctx.lineWidth = 1;
    ctx.setLineDash(b.kind === 'FVG' ? [2, 3] : [6, 3]);
    ctx.strokeRect(x + 0.5, top + 0.5, paneW - x - 1, hh);
    ctx.setLineDash([]);
  }
}
// Volume profile histogram pinned to the right edge with the POC line
function drawVolumeProfile(paneW) {
  if (!D.vp || !D.vp.bars.length) return;
  const maxPct = Math.max(...D.vp.bars.map(b => b.pct)) || 1;
  const maxW = Math.min(paneW * 0.13, 110);
  for (const b of D.vp.bars) {
    const y1 = series.priceToCoordinate(b.high), y2 = series.priceToCoordinate(b.low);
    if (y1 === null || y2 === null) continue;
    const top = Math.min(y1, y2), hh = Math.max(1, Math.abs(y2 - y1) - 1);
    const w = Math.max(1, (b.pct / maxPct) * maxW);
    ctx.fillStyle = rgba(C.vp, b.value ? 0.32 : 0.13);
    ctx.fillRect(paneW - w, top, w, hh);
  }
  const yPoc = series.priceToCoordinate(D.vp.poc);
  if (yPoc !== null) {
    ctx.strokeStyle = rgba(C.vp, 0.55); ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(0, yPoc); ctx.lineTo(paneW, yPoc); ctx.stroke();
    ctx.setLineDash([]);
    if (D.vp.va_low !== undefined) {
      const yVA = series.priceToCoordinate(D.vp.va_low), yVH = series.priceToCoordinate(D.vp.va_high);
      if (yVA !== null && yVH !== null) {
        ctx.fillStyle = rgba(C.vp, 0.5);
        ctx.font = '600 10px -apple-system,Segoe UI,Roboto,Arial';
        ctx.fillText('POC ' + fmt(D.vp.poc), paneW - 96, (yVA + yVH) / 2 + 4);
        ctx.font = '11px -apple-system,Segoe UI,Roboto,Arial';
      }
    }
  }
}
// Resting liquidity: a small dot on every candle that formed the level
function drawLiquidity(ts, paneW) {
  for (const L of D.liq) {
    if (L.status !== 'resting') continue;
    const y = series.priceToCoordinate(L.price);
    if (y === null) continue;
    const col = L.side === 'BSL' ? C.bsl : C.ssl;
    for (const i of L.touches) {
      const x = ts.logicalToCoordinate(i);
      if (x === null || x < 0 || x > paneW) continue;
      ctx.beginPath(); ctx.arc(x, y, 2.5, 0, 2 * Math.PI);
      ctx.fillStyle = col; ctx.fill();
    }
  }
}
// Entry, stop and target of the newest setup that is still waiting or open
function drawPlan(ts, paneW) {
  if (!D.plan) return;
  const x = Math.max(0, ts.logicalToCoordinate(D.plan.start) ?? 0);
  const rows = [['Entry', D.plan.entry, '#5b9bff'], ['Stop', D.plan.stop, '#f43f5e'], ['Target', D.plan.target, '#26a69a']]
    .map(([name, p, col]) => ({ text: name + ' ' + fmt(p), col, y: p === null ? null : series.priceToCoordinate(p) }))
    .filter(r => r.y !== null).sort((a, b) => a.y - b.y);
  let prev = -Infinity;
  for (const r of rows) {
    ctx.strokeStyle = r.col; ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(x, r.y); ctx.lineTo(paneW, r.y); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = r.col;
    ctx.fillRect(x - 4, r.y - 2, 5, 5);                       // small dot at the signal bar
    const ly = Math.max(r.y - 5, prev + 13);                  // keep labels from covering each other
    prev = ly;
    ctx.fillStyle = r.col; ctx.fillText(r.text, x + 8, ly);
  }
}
// Nearest support = possible buy area, nearest resistance = possible sell area (small edge tag)
function drawAreas(paneW, paneH) {
  ctx.save();
  ctx.font = '600 10px -apple-system,Segoe UI,Roboto,Arial';
  for (const a of D.areas) {
    const y1 = series.priceToCoordinate(a.high), y2 = series.priceToCoordinate(a.low);
    if (y1 === null || y2 === null) continue;
    const buy = a.side === 'buy', mid = (y1 + y2) / 2;
    const y = Math.min(Math.max(mid, 24), paneH - 12);        // off-screen areas stick to the edge
    const text = (buy ? 'BUY' : 'SELL') + (a.against_trend ? ' · against trend' : '');
    const w = ctx.measureText(text).width + 16, x = paneW - w - 8;
    ctx.fillStyle = buy ? 'rgba(38,166,154,0.18)' : 'rgba(239,83,80,0.18)';
    ctx.beginPath(); ctx.roundRect(x, y - 8, w, 16, 8); ctx.fill();
    ctx.fillStyle = buy ? '#26a69a' : '#ef5350';
    ctx.textAlign = 'center';
    ctx.fillText(text, x + w / 2, y + 3);
    ctx.textAlign = 'left';
  }
  ctx.restore();
}
(function loop() { draw(); requestAnimationFrame(loop); })();

// ---------- legend ----------
const lg = document.getElementById('legend');
function legend(c) {
  if (!c) c = D.candles[D.candles.length - 1];
  const ch = c.close - c.open, col = ch >= 0 ? '#26a69a' : '#ef5350';
  let extra = '';
  if (D.vwap.length) extra += `<span class="k" style="background:${C.vwap}"></span>VWAP`;
  if (D.vp) extra += `<span class="k" style="background:${rgba(C.vp,.6)}"></span>volume profile`;
  if (D.fvgs.length) extra += `<span class="k" style="background:${rgba(C.fvgBull,.6)}"></span><span class="k" style="background:${rgba(C.fvgBear,.6)};margin-left:0"></span>FVG`;
  if (D.obs.length) extra += `<span class="k" style="background:${rgba(C.obBull,.6)}"></span><span class="k" style="background:${rgba(C.obBear,.6)};margin-left:0"></span>order block`;
  lg.innerHTML = `<b>${D.title}</b> &nbsp;O <span style="color:${col}">${fmt(c.open)}</span> H <span style="color:${col}">${fmt(c.high)}</span> L <span style="color:${col}">${fmt(c.low)}</span> C <span style="color:${col}">${fmt(c.close)}</span>` +
    `<br><span class="k" style="background:${rgba(C.sup,.7)}"></span>support<span class="k" style="background:${rgba(C.res,.7)}"></span>resistance<span class="k" style="background:${rgba(C.htf,.7)}"></span>higher TF<span class="k" style="background:${C.bsl}"></span>BSL<span class="k" style="background:${C.ssl}"></span>SSL<span class="k" style="background:${C.period}"></span>PD/PW/PM` + extra;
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
