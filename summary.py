"""Plain-English readout of an Analysis for the chart page."""
from __future__ import annotations

from levels import Analysis, nearest


def brief(an: Analysis) -> dict:
    """Return {'tone': 'bullish'|'bearish'|'neutral', 'headline': str, 'lines': [str, ...]}."""
    price = an.price
    d = 2 if price >= 20 else 4
    f = lambda x: f"{x:,.{d}f}"
    struct_word = {"uptrend": "Uptrend", "downtrend": "Downtrend",
                   "range / transition": "Range / transition", "unclear": "Unclear structure"}[an.structure]
    tone = "bullish" if an.trend_score >= 20 else "bearish" if an.trend_score <= -20 else "neutral"
    headline = f"{struct_word} · {an.regime} · trend score {an.trend_score:+d}"
    lines = []

    lines.append(f"Price {f(price)} ({an.change_pct:+.2f}%) with RSI {an.rsi:.0f} and ADX {an.adx:.0f} ({an.regime}).")

    sup = nearest(an.zones + an.htf_zones, price, "support")
    res = nearest(an.zones + an.htf_zones, price, "resistance")
    parts = []
    if sup:
        parts.append(f"support {f(sup.low)}–{f(sup.high)} "
                     f"({(price / sup.high - 1) * 100:+.1f}% away, score {sup.score:.0f})")
    if res:
        parts.append(f"resistance {f(res.low)}–{f(res.high)} "
                     f"({(res.low / price - 1) * 100:+.1f}% away, score {res.score:.0f})")
    if parts:
        lines.append("Nearest zones: " + "; ".join(parts) + ".")

    live = [s for s in an.setups if s.status in ("waiting", "open")]
    s = live[-1] if live else (an.setups[-1] if an.setups else None)
    if s is None:
        lines.append("No graded setup in the last 15 candles — wait for a candle pattern at a zone.")
    else:
        side = "BUY" if s.side == "long" else "SELL"
        tgt = f" target {f(s.target)}" if s.target is not None else " (no target zone)"
        rr = f", R:R {s.rr:.1f}" if s.rr else ""
        lines.append(f"Latest setup: {s.pattern} {side} grade {s.grade} ({s.status}) — "
                     f"entry {f(s.entry)}, stop {f(s.stop)}{tgt}{rr}.")

    if an.fib:
        fp = an.fib.levels
        gp_lo, gp_hi = fp["50.0%"], fp["61.8%"]
        low, high = min(gp_lo, gp_hi), max(gp_lo, gp_hi)
        if low <= price <= high:
            fib_txt = "price is inside the 50–61.8% golden pocket"
        elif price > high:
            fib_txt = f"price is above the golden pocket ({f(low)}–{f(high)})"
        else:
            fib_txt = f"price is below the golden pocket ({f(low)}–{f(high)})"
        lines.append(f"Fib ({an.fib.direction} leg): {fib_txt}.")

    return {"tone": tone, "headline": headline, "lines": lines}
