"""
Analysis engine: everything here is pure pandas/numpy so it can be tested
without Streamlit or an internet connection.

Input DataFrame: index = timestamps (ascending), columns Open, High, Low, Close, Volume.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import numpy as np
import pandas as pd


# ----------------------------------------------------------------------------
# Basic indicators
# ----------------------------------------------------------------------------
def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Wilder's Average True Range."""
    h, l, c = (df[k].to_numpy(dtype=float) for k in ("High", "Low", "Close"))
    prev_c = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - prev_c), np.abs(l - prev_c)))
    return pd.Series(tr, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=1).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=1).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=1).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=1).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    h, l = df["High"], df["Low"]
    up = h.diff()
    dn = -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    a = atr(df, n)
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / a
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean().fillna(0)


# ----------------------------------------------------------------------------
# Data classes
# ----------------------------------------------------------------------------
@dataclass
class Swing:
    i: int
    time: pd.Timestamp
    price: float
    kind: str           # "high" | "low"
    label: str = ""     # HH / HL / LH / LL


@dataclass
class Zone:
    low: float
    high: float
    start_time: pd.Timestamp
    touches: int
    score: float
    role: str           # "support" | "resistance" | "at price"
    flipped: bool = False
    htf: bool = False
    confluence: bool = False
    last_touch_time: pd.Timestamp | None = None

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2


@dataclass
class LiquidityLevel:
    price: float
    side: str           # "BSL" (above highs) | "SSL" (below lows)
    kind: str           # "equal highs" / "equal lows" / "prev day high" ...
    start_time: pd.Timestamp
    status: str = "resting"   # resting | swept | taken
    event_time: pd.Timestamp | None = None
    count: int = 1
    touch_times: list = field(default_factory=list)   # candles that formed the level


@dataclass
class FibResult:
    start_price: float
    end_price: float
    start_time: pd.Timestamp
    end_time: pd.Timestamp
    direction: str      # "up" (retrace down) | "down" (retrace up)
    levels: dict = field(default_factory=dict)   # label -> price


@dataclass
class Pattern:
    i: int
    time: pd.Timestamp
    name: str
    bias: str           # bullish | bearish | neutral
    at_zone: bool = False
    zone_role: str = ""


@dataclass
class Setup:
    time: pd.Timestamp
    pattern: str
    side: str           # long | short
    entry: float
    stop: float
    target: float | None
    rr: float | None
    grade: str
    reasons: list = field(default_factory=list)
    status: str = "waiting"   # waiting | open | target hit | stopped | cancelled


# ----------------------------------------------------------------------------
# Swings and market structure
# ----------------------------------------------------------------------------
def find_swings(df: pd.DataFrame, left: int = 5, right: int | None = None) -> list[Swing]:
    """Fractal pivots: a swing high is the highest high of `left` bars before
    and `right` bars after it. The last `right` bars cannot be confirmed yet."""
    right = left if right is None else right
    hi, lo = df["High"].to_numpy(), df["Low"].to_numpy()
    n = len(df)
    out: list[Swing] = []
    for i in range(left, n - right):
        wh = hi[i - left:i + right + 1]
        wl = lo[i - left:i + right + 1]
        if hi[i] == wh.max() and (hi[i - left:i] < hi[i]).all():
            out.append(Swing(i, df.index[i], float(hi[i]), "high"))
        if lo[i] == wl.min() and (lo[i - left:i] > lo[i]).all():
            out.append(Swing(i, df.index[i], float(lo[i]), "low"))
    out.sort(key=lambda s: (s.i, s.kind))
    return out


def label_structure(swings: list[Swing]) -> list[Swing]:
    last_h = last_l = None
    for s in swings:
        if s.kind == "high":
            if last_h is not None:
                s.label = "HH" if s.price > last_h else "LH"
            last_h = s.price
        else:
            if last_l is not None:
                s.label = "HL" if s.price > last_l else "LL"
            last_l = s.price
    return swings


def structure_trend(swings: list[Swing]) -> str:
    highs = [s for s in swings if s.kind == "high" and s.label]
    lows = [s for s in swings if s.kind == "low" and s.label]
    if not highs or not lows:
        return "unclear"
    h, l = highs[-1].label, lows[-1].label
    if h == "HH" and l == "HL":
        return "uptrend"
    if h == "LH" and l == "LL":
        return "downtrend"
    return "range / transition"


# ----------------------------------------------------------------------------
# Support / resistance zones
# ----------------------------------------------------------------------------
def _reaction(high: np.ndarray, low: np.ndarray, s: Swing, a: np.ndarray, look: int = 10) -> float:
    """How far price moved away from the pivot in the next `look` bars, in ATRs."""
    j = min(len(high), s.i + 1 + look)
    if j <= s.i + 1:
        return 0.0
    if s.kind == "high":
        move = s.price - low[s.i + 1:j].min()
    else:
        move = high[s.i + 1:j].max() - s.price
    return float(max(move, 0) / max(a[s.i], 1e-12))


def build_zones(df: pd.DataFrame, swings: list[Swing], tol_atr: float = 0.5,
                max_per_side: int = 4, min_touches: int = 2, htf: bool = False,
                max_dist_atr: float = 15.0) -> list[Zone]:
    if df.empty or not swings:
        return []
    a = atr(df).to_numpy()
    cur_atr = float(a[-1])
    tol = tol_atr * cur_atr
    price = float(df["Close"].iloc[-1])
    n = len(df)
    high, low = df["High"].to_numpy(), df["Low"].to_numpy()
    vol = df["Volume"].to_numpy(dtype=float)
    med_vol = float(np.nanmedian(vol)) if np.nanmedian(vol) > 0 else 1.0

    ss = sorted(swings, key=lambda s: s.price)
    clusters: list[list[Swing]] = []
    for s in ss:
        # anchor each cluster at its lowest pivot so a zone can never be wider than `tol`
        if clusters and s.price - clusters[-1][0].price <= tol:
            clusters[-1].append(s)
        else:
            clusters.append([s])

    zones: list[Zone] = []
    for cl in clusters:
        if len(cl) < min_touches:
            continue
        prices = [s.price for s in cl]
        lo, hi = min(prices), max(prices)
        pad = max(0.0, 0.15 * cur_atr - (hi - lo)) / 2
        lo, hi = lo - pad, hi + pad
        touches = len(cl)
        react = float(np.mean([_reaction(high, low, s, a) for s in cl]))
        last_i = max(s.i for s in cl)
        recency = float(np.exp(-(n - 1 - last_i) / max(n / 3, 1)))
        volrel = float(np.mean([vol[s.i] for s in cl]) / med_vol) if med_vol else 1.0
        score = (min(touches, 6) / 6 * 40 + min(react, 4) / 4 * 30 +
                 recency * 20 + min(volrel, 2) / 2 * 10)
        if lo > price:
            role = "resistance"
        elif hi < price:
            role = "support"
        else:
            role = "at price"
        n_high = sum(s.kind == "high" for s in cl)
        n_low = touches - n_high
        flipped = (role == "support" and n_high > n_low) or (role == "resistance" and n_low > n_high)
        zones.append(Zone(lo, hi, min(s.time for s in cl), touches, round(score, 1), role,
                          flipped, htf, False, max(s.time for s in cl)))

    near = [z for z in zones if abs(z.mid - price) <= max_dist_atr * cur_atr] or zones

    def pick(cands):
        # strongest first, skipping zones crowded within ~1 ATR of one already chosen
        chosen = []
        for z in sorted(cands, key=lambda z: -z.score):
            if all(abs(z.mid - c.mid) > 1.0 * cur_atr for c in chosen):
                chosen.append(z)
            if len(chosen) >= max_per_side:
                break
        return chosen
    sup = pick([z for z in near if z.role == "support"])
    res = pick([z for z in near if z.role == "resistance"])
    at = sorted([z for z in near if z.role == "at price"], key=lambda z: -z.score)[:1]
    return sorted(sup + res + at, key=lambda z: z.mid)


def mark_confluence(ltf: list[Zone], htf: list[Zone], bonus: float = 10.0) -> None:
    for z in ltf:
        for h in htf:
            if z.low <= h.high and h.low <= z.high:
                z.confluence = True
                z.score = round(min(100.0, z.score + bonus), 1)
                break


def nearest(zones: list[Zone], price: float, role: str) -> Zone | None:
    cands = [z for z in zones if z.role == role]
    if not cands:
        return None
    if role == "support":
        return max(cands, key=lambda z: z.high)
    return min(cands, key=lambda z: z.low)


# ----------------------------------------------------------------------------
# Liquidity
# ----------------------------------------------------------------------------
def _check_level(df: pd.DataFrame, level: float, side: str, after_i: int):
    """Return (status, event_time) for a level, looking at candles after `after_i`.

    taken = some candle closed beyond the level (event = that candle). This wins even
    when the level was swept earlier. swept = only wicks went beyond (event = first one)."""
    seg = df.iloc[after_i + 1:]
    if side == "BSL":
        wick, close = seg["High"] > level, seg["Close"] > level
    else:
        wick, close = seg["Low"] < level, seg["Close"] < level
    if close.any():
        return ("taken", close.idxmax())
    if wick.any():
        return ("swept", wick.idxmax())
    return ("resting", None)


def equal_levels(df: pd.DataFrame, swings: list[Swing], eq_atr: float = 0.15,
                 lookback_swings: int = 40) -> list[LiquidityLevel]:
    if df.empty:
        return []
    cur_atr = float(atr(df).iloc[-1])
    tol = eq_atr * cur_atr
    out: list[LiquidityLevel] = []
    for kind, side in (("high", "BSL"), ("low", "SSL")):
        pts = [s for s in swings if s.kind == kind][-lookback_swings:]
        used = set()
        for a_idx, s in enumerate(pts):
            if a_idx in used:
                continue
            grp = [s]
            for b_idx in range(a_idx + 1, len(pts)):
                if b_idx not in used and abs(pts[b_idx].price - s.price) <= tol:
                    grp.append(pts[b_idx]); used.add(b_idx)
            if len(grp) >= 2:
                used.add(a_idx)
                lvl = max(g.price for g in grp) if side == "BSL" else min(g.price for g in grp)
                last_i = max(g.i for g in grp)
                # ignore pools already run through *between* the touches
                status, et = _check_level(df, lvl, side, last_i)
                out.append(LiquidityLevel(lvl, side, f"equal {kind}s", min(g.time for g in grp),
                                          status, et, len(grp), sorted(g.time for g in grp)))
    return out


def relevant_liquidity(df: pd.DataFrame, levels: list[LiquidityLevel], per_side: int = 3,
                       max_dist_atr: float = 10.0) -> list[LiquidityLevel]:
    """Keep untaken pools closest to price (resting first, then recently swept)."""
    price = float(df["Close"].iloc[-1]); a = float(atr(df).iloc[-1])
    out = []
    for side in ("BSL", "SSL"):
        c = [L for L in levels if L.side == side and L.status != "taken"
             and abs(L.price - price) <= max_dist_atr * a]
        c.sort(key=lambda L: (L.status != "resting", abs(L.price - price)))
        out += c[:per_side]
    return out


def period_levels(df: pd.DataFrame, intraday: bool) -> list[LiquidityLevel]:
    """Previous day/week high-low for intraday charts, previous week/month for daily+."""
    if len(df) < 5:
        return []
    idx = df.index.tz_localize(None) if df.index.tz is not None else df.index
    rules = [("D", "day"), ("W", "week")] if intraday else [("W", "week"), ("M", "month")]
    out = []
    for freq, name in rules:
        per = idx.to_period(freq)
        uniq = per.unique()
        if len(uniq) < 2:
            continue
        cur, prev = uniq[-1], uniq[-2]
        prev_mask = per == prev
        start_pos = int(np.argmax(per == cur))
        for side, col, fn, label in (("BSL", "High", "max", f"prev {name} high"),
                                     ("SSL", "Low", "min", f"prev {name} low")):
            prev_bars = df.loc[prev_mask, col]
            lvl = float(getattr(prev_bars, fn)())
            made_at = prev_bars.idxmax() if side == "BSL" else prev_bars.idxmin()
            status, et = _check_level(df, lvl, side, start_pos - 1)
            out.append(LiquidityLevel(lvl, side, label, df.index[start_pos], status, et,
                                      touch_times=[made_at]))
    return out


# ----------------------------------------------------------------------------
# Fibonacci (zigzag-based)
# ----------------------------------------------------------------------------
def zigzag(df: pd.DataFrame, thresh_atr: float = 3.0) -> list[Swing]:
    """Confirmed zigzag pivots plus the current running extreme as the last point."""
    if len(df) < 3:
        return []
    a = atr(df).to_numpy()
    hi, lo = df["High"].to_numpy(), df["Low"].to_numpy()
    piv: list[Swing] = []
    direction = 0
    ext_i = 0
    ext_hi, ext_lo = hi[0], lo[0]
    hi_i = lo_i = 0
    for i in range(1, len(df)):
        th = thresh_atr * a[i]
        if direction >= 0:
            if hi[i] > ext_hi:
                ext_hi, hi_i = hi[i], i
            if direction == 1 and ext_hi - lo[i] >= th:
                piv.append(Swing(hi_i, df.index[hi_i], float(ext_hi), "high"))
                direction, ext_lo, lo_i = -1, lo[i], i
                continue
        if direction <= 0:
            if lo[i] < ext_lo:
                ext_lo, lo_i = lo[i], i
            if direction == -1 and hi[i] - ext_lo >= th:
                piv.append(Swing(lo_i, df.index[lo_i], float(ext_lo), "low"))
                direction, ext_hi, hi_i = 1, hi[i], i
                continue
        if direction == 0:
            if ext_hi - lo[i] >= th and hi_i < i:
                piv.append(Swing(hi_i, df.index[hi_i], float(ext_hi), "high"))
                direction, ext_lo, lo_i = -1, lo[i], i
            elif hi[i] - ext_lo >= th and lo_i < i:
                piv.append(Swing(lo_i, df.index[lo_i], float(ext_lo), "low"))
                direction, ext_hi, hi_i = 1, hi[i], i
    # running extreme
    if direction == 1:
        piv.append(Swing(hi_i, df.index[hi_i], float(ext_hi), "high"))
    elif direction == -1:
        piv.append(Swing(lo_i, df.index[lo_i], float(ext_lo), "low"))
    return piv


FIB_RATIOS = [0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0]
FIB_EXT = [1.272, 1.618]


def auto_fib(df: pd.DataFrame, thresh_atr: float = 3.0) -> FibResult | None:
    zz = zigzag(df, thresh_atr)
    if len(zz) < 2:
        return None
    price = float(df["Close"].iloc[-1])
    s, e = zz[-2], zz[-1]                     # leg still in progress
    if len(zz) >= 3:
        a, b = zz[-3], zz[-2]                 # last completed leg
        in_prev = min(a.price, b.price) <= price <= max(a.price, b.price)
        # If price is pulling back inside the last completed leg, measure that leg;
        # otherwise a new leg has extended beyond it, so measure the new one.
        if in_prev and abs(b.price - a.price) >= abs(e.price - b.price):
            s, e = a, b
    rng = e.price - s.price
    if rng == 0:
        return None
    direction = "up" if rng > 0 else "down"
    levels = {}
    for r in FIB_RATIOS:
        levels[f"{r * 100:.1f}%"] = e.price - rng * r
    for x in FIB_EXT:
        levels[f"{x * 100:.1f}% ext"] = s.price + rng * x
    return FibResult(s.price, e.price, s.time, e.time, direction, levels)


# ----------------------------------------------------------------------------
# Candlestick patterns
# ----------------------------------------------------------------------------
def detect_patterns(df: pd.DataFrame, lookback: int = 60) -> list[Pattern]:
    o, h, l, c = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    a = atr(df).to_numpy()
    e20 = ema(df["Close"], 20).to_numpy()
    out: list[Pattern] = []
    start = max(2, len(df) - lookback)
    for i in range(start, len(df)):
        rng = h[i] - l[i]
        if rng <= 0:
            continue
        body = abs(c[i] - o[i])
        up_w = h[i] - max(o[i], c[i])
        lo_w = min(o[i], c[i]) - l[i]
        prior_down = c[i - 1] < e20[i - 1] or c[i - 2] > c[i - 1]
        prior_up = c[i - 1] > e20[i - 1] or c[i - 2] < c[i - 1]
        t = df.index[i]
        b1 = abs(c[i - 1] - o[i - 1])

        # Engulfing (needs a meaningful first body)
        if b1 > 0.1 * a[i]:
            if c[i - 1] < o[i - 1] and c[i] > o[i] and c[i] >= o[i - 1] and o[i] <= c[i - 1] and body > b1:
                out.append(Pattern(i, t, "Bullish engulfing", "bullish")); continue
            if c[i - 1] > o[i - 1] and c[i] < o[i] and c[i] <= o[i - 1] and o[i] >= c[i - 1] and body > b1:
                out.append(Pattern(i, t, "Bearish engulfing", "bearish")); continue
        # Morning / evening star
        b2 = abs(c[i - 2] - o[i - 2])
        if b2 > 0.6 * a[i] and b1 < 0.35 * b2 and body > 0.5 * b2:
            mid2 = (o[i - 2] + c[i - 2]) / 2
            if c[i - 2] < o[i - 2] and c[i] > o[i] and c[i] > mid2:
                out.append(Pattern(i, t, "Morning star", "bullish")); continue
            if c[i - 2] > o[i - 2] and c[i] < o[i] and c[i] < mid2:
                out.append(Pattern(i, t, "Evening star", "bearish")); continue
        # Hammer family
        if body <= 0.35 * rng and lo_w >= 2 * max(body, 1e-12) and up_w <= 0.25 * rng and rng > 0.6 * a[i]:
            out.append(Pattern(i, t, "Hammer" if prior_down else "Hanging man",
                               "bullish" if prior_down else "bearish")); continue
        if body <= 0.35 * rng and up_w >= 2 * max(body, 1e-12) and lo_w <= 0.25 * rng and rng > 0.6 * a[i]:
            out.append(Pattern(i, t, "Shooting star" if prior_up else "Inverted hammer",
                               "bearish" if prior_up else "bullish")); continue
        # Doji
        if body <= 0.08 * rng and rng > 0.5 * a[i]:
            out.append(Pattern(i, t, "Doji", "neutral"))
    return out


def tag_patterns_at_zones(df: pd.DataFrame, patterns: list[Pattern], zones: list[Zone],
                          near_atr: float = 0.3) -> None:
    a = atr(df).to_numpy()
    for p in patterns:
        hi, lo = df["High"].iloc[p.i], df["Low"].iloc[p.i]
        pad = near_atr * a[p.i]
        for z in zones:
            if lo - pad <= z.high and hi + pad >= z.low:
                p.at_zone = True
                p.zone_role = z.role
                break


# ----------------------------------------------------------------------------
# Trend score, regime, grading, sizing
# ----------------------------------------------------------------------------
def trend_score(df: pd.DataFrame, structure: str) -> int:
    c = df["Close"]
    e20, e50 = ema(c, 20), ema(c, 50)
    s = 0
    s += 40 if structure == "uptrend" else -40 if structure == "downtrend" else 0
    s += 20 if c.iloc[-1] > e50.iloc[-1] else -20
    lb = min(10, len(e50) - 1)
    if lb > 0:
        s += 20 if e50.iloc[-1] > e50.iloc[-1 - lb] else -20
    s += 20 if e20.iloc[-1] > e50.iloc[-1] else -20
    return int(max(-100, min(100, s)))


def regime(adx_val: float) -> str:
    if adx_val >= 25:
        return "trending"
    if adx_val < 20:
        return "ranging"
    return "transitional"


def position_size(capital: float, risk_pct: float, entry: float, stop: float,
                  lot_size: float = 1) -> dict:
    risk_amt = capital * risk_pct / 100
    per_unit = abs(entry - stop)
    if per_unit <= 0:
        return {"qty": 0, "risk_amount": risk_amt, "risk_per_unit": 0, "position_value": 0}
    qty = int(risk_amt // (per_unit * lot_size)) * lot_size
    return {"qty": qty, "risk_amount": round(risk_amt, 2), "risk_per_unit": round(per_unit, 4),
            "actual_risk": round(qty * per_unit, 2), "position_value": round(qty * entry, 2)}


def setup_status(df: pd.DataFrame, i: int, side: str, entry: float, stop: float,
                 target: float | None) -> str:
    """What happened to a setup after its signal candle `i`.

    waiting = entry not reached yet; open = entry reached, still running;
    cancelled = price passed the stop before the entry. When one candle covers
    both the stop and the entry or target, the order is unknown, so assume the worse."""
    long = side == "long"
    entered = False
    for hi, lo in zip(df["High"].iloc[i + 1:], df["Low"].iloc[i + 1:]):
        hit_entry = hi >= entry if long else lo <= entry
        hit_stop = lo <= stop if long else hi >= stop
        entered = entered or hit_entry
        if hit_stop:
            return "stopped" if entered else "cancelled"
        if entered and target is not None and (hi >= target if long else lo <= target):
            return "target hit"
    return "open" if entered else "waiting"


def grade_setups(df: pd.DataFrame, patterns: list[Pattern], zones: list[Zone],
                 trend: str, recent: int = 15) -> list[Setup]:
    a = atr(df).to_numpy()
    vol = df["Volume"].astype(float)
    avg_vol = vol.rolling(20, min_periods=1).mean().to_numpy()
    out = []
    for p in patterns:
        if p.i < len(df) - recent or p.bias == "neutral" or not p.at_zone:
            continue
        side = "long" if p.bias == "bullish" else "short"
        hi, lo = float(df["High"].iloc[p.i]), float(df["Low"].iloc[p.i])
        buf = 0.1 * a[p.i]
        entry = hi + buf if side == "long" else lo - buf
        stop = lo - buf if side == "long" else hi + buf
        if side == "long":
            tz = [z for z in zones if z.low > entry]
            target = min(tz, key=lambda z: z.low).low if tz else None
        else:
            tz = [z for z in zones if z.high < entry]
            target = max(tz, key=lambda z: z.high).high if tz else None
        rr = abs(target - entry) / abs(entry - stop) if target is not None and entry != stop else None
        reasons, pts = [], 0
        with_trend = (side == "long" and trend == "uptrend") or (side == "short" and trend == "downtrend")
        if with_trend:
            pts += 1; reasons.append("with trend")
        else:
            reasons.append("counter-trend or no clear trend")
        right_zone = (side == "long" and p.zone_role in ("support", "at price")) or \
                     (side == "short" and p.zone_role in ("resistance", "at price"))
        if right_zone:
            pts += 1; reasons.append("at a zone near current price" if p.zone_role == "at price" else f"at {p.zone_role} zone")
        else:
            reasons.append(f"pattern at the wrong kind of zone ({p.zone_role})")
        if vol.iloc[p.i] > 1.2 * avg_vol[p.i]:
            pts += 1; reasons.append("above-average volume")
        if rr is not None and rr >= 3:
            pts += 2; reasons.append(f"R:R {rr:.1f}")
        elif rr is not None and rr >= 2:
            pts += 1; reasons.append(f"R:R {rr:.1f}")
        else:
            reasons.append("R:R below 2 or no target zone")
        if not right_zone or rr is None or rr < 2:
            grade = "C"
        elif with_trend and pts >= 4:
            grade = "A+"
        elif with_trend:
            grade = "A"
        else:
            grade = "B"
        out.append(Setup(p.time, p.name, side, round(float(entry), 4), round(float(stop), 4),
                         None if target is None else round(float(target), 4),
                         None if rr is None else round(float(rr), 2), grade, reasons,
                         setup_status(df, p.i, side, entry, stop, target)))
    return out


# ----------------------------------------------------------------------------
# Fair value gaps, order blocks, volume profile, VWAP
# ----------------------------------------------------------------------------
@dataclass
class FVG:
    i: int
    time: pd.Timestamp
    low: float
    high: float
    side: str           # "bullish" | "bearish"
    filled: bool = False


@dataclass
class OrderBlock:
    i: int
    time: pd.Timestamp
    low: float
    high: float
    side: str           # "bullish" (demand) | "bearish" (supply)
    touched: bool = False
    broken: bool = False


def fair_value_gaps(df: pd.DataFrame, min_atr: float = 0.25, lookback: int = 120,
                    max_keep: int = 8) -> list[FVG]:
    """3-candle imbalances: a gap between candle i-2 and candle i that price has not
    fully closed (bullish: low[i] > high[i-2]; bearish mirrored)."""
    if len(df) < 3:
        return []
    a = atr(df).to_numpy()
    h, l = df["High"].to_numpy(), df["Low"].to_numpy()
    out: list[FVG] = []
    for i in range(max(2, len(df) - lookback), len(df)):
        if l[i] - h[i - 2] >= min_atr * a[i]:
            low, high, side = float(h[i - 2]), float(l[i]), "bullish"
        elif h[i] - l[i - 2] <= -min_atr * a[i]:
            low, high, side = float(h[i]), float(l[i - 2]), "bearish"
        else:
            continue
        filled = bool((l[i + 1:] <= low).any()) if side == "bullish" else bool((h[i + 1:] >= high).any())
        out.append(FVG(i, df.index[i], low, high, side, filled))
    return out[-max_keep:]


def order_blocks(df: pd.DataFrame, swings: list[Swing], lookback: int = 120,
                 move_atr: float = 1.5, max_keep: int = 8) -> list[OrderBlock]:
    """Swing candle kept as supply/demand when price moved away strongly and never
    closed through it. A light-weight proxy, not full ICT order-block logic."""
    if len(df) < 3:
        return []
    a = atr(df).to_numpy()
    h, l, c = (df[k].to_numpy() for k in ("High", "Low", "Close"))
    n = len(df)
    out: list[OrderBlock] = []
    for s in swings:
        if s.i < max(1, n - lookback) or s.i >= n - 1:
            continue
        j = min(n, s.i + 6)
        if s.kind == "high":
            move = s.price - l[s.i + 1:j].min()
            if move < move_atr * a[s.i]:
                continue
            touched = bool((h[s.i + 1:] >= l[s.i]).any())
            broken = bool((c[s.i + 1:] > h[s.i]).any())
            side = "bearish"
        else:
            move = h[s.i + 1:j].max() - s.price
            if move < move_atr * a[s.i]:
                continue
            touched = bool((l[s.i + 1:] <= h[s.i]).any())
            broken = bool((c[s.i + 1:] < l[s.i]).any())
            side = "bullish"
        out.append(OrderBlock(s.i, s.time, float(l[s.i]), float(h[s.i]), side, touched, broken))
    live = [b for b in out if not b.broken]
    return sorted(live, key=lambda b: b.i)[-max_keep:]


def volume_profile(df: pd.DataFrame, bins: int = 24, lookback: int = 200,
                   value_pct: float = 0.7) -> dict | None:
    """Volume by price over the last `lookback` candles with POC and value area."""
    seg = df.tail(lookback)
    if seg.empty:
        return None
    lo, hi = float(seg["Low"].min()), float(seg["High"].max())
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return None
    edges = np.linspace(lo, hi, bins + 1)
    vols = np.zeros(bins)
    for h, l, v in zip(seg["High"].to_numpy(), seg["Low"].to_numpy(), seg["Volume"].to_numpy(dtype=float)):
        if v <= 0:
            continue
        i0 = int(np.clip(np.searchsorted(edges, l, side="right") - 1, 0, bins - 1))
        i1 = int(np.clip(np.searchsorted(edges, h, side="right") - 1, 0, bins - 1))
        vols[i0:i1 + 1] += v / (i1 - i0 + 1)
    total = float(vols.sum())
    if total <= 0:
        return None
    poc_i = int(np.argmax(vols))
    lo_i = hi_i = poc_i
    acc = float(vols[poc_i])
    while acc < value_pct * total and (lo_i > 0 or hi_i < bins - 1):
        up = float(vols[hi_i + 1]) if hi_i < bins - 1 else -1.0
        dn = float(vols[lo_i - 1]) if lo_i > 0 else -1.0
        if up >= dn:
            hi_i += 1
            acc += up
        else:
            lo_i -= 1
            acc += dn
    return {
        "poc": float((edges[poc_i] + edges[poc_i + 1]) / 2),
        "va_low": float(edges[lo_i]),
        "va_high": float(edges[hi_i + 1]),
        "bars": [{"low": float(edges[k]), "high": float(edges[k + 1]),
                  "pct": round(float(vols[k] / total), 4), "value": lo_i <= k <= hi_i}
                 for k in range(bins)],
    }


def vwap(df: pd.DataFrame, intraday: bool = False) -> pd.Series:
    """Volume-weighted average price; resets each session on intraday charts."""
    tp = (df["High"] + df["Low"] + df["Close"]) / 3
    vol = df["Volume"].astype(float).clip(lower=0)
    if intraday:
        day = df.index.normalize()
        pv = (tp * vol).groupby(day).cumsum()
        cv = vol.groupby(day).cumsum()
    else:
        pv = (tp * vol).cumsum()
        cv = vol.cumsum()
    return (pv / cv.replace(0, np.nan)).fillna(tp).astype(float)


# ----------------------------------------------------------------------------
# One-call analysis
# ----------------------------------------------------------------------------
@dataclass
class Analysis:
    price: float
    change_pct: float
    atr: float
    adx: float
    rsi: float
    regime: str
    structure: str
    trend_score: int
    swings: list
    zones: list
    htf_zones: list
    liquidity: list
    fib: FibResult | None
    patterns: list
    setups: list
    ema: dict


def find_zones(df: pd.DataFrame, htf_df: pd.DataFrame | None = None, swing_len: int = 5,
               zone_tol_atr: float = 0.5, max_zones: int = 4) -> tuple[list, list, list]:
    """Labelled swings, chart zones and higher-timeframe zones as of the last candle.
    Shared by the chart and the backtest so both follow the same rules."""
    swings = label_structure(find_swings(df, swing_len))
    zones = build_zones(df, swings, zone_tol_atr, max_zones)
    htf_zones = []
    if htf_df is not None and len(htf_df) >= 30:
        hs = find_swings(htf_df, max(2, swing_len - 1))
        htf_zones = build_zones(htf_df, hs, zone_tol_atr, max(1, min(2, max_zones)), htf=True)
        # re-evaluate HTF roles against the latest LTF price
        p = float(df["Close"].iloc[-1])
        for z in htf_zones:
            z.role = "resistance" if z.low > p else "support" if z.high < p else "at price"
        mark_confluence(zones, htf_zones)
    return swings, zones, htf_zones


def analyze(df: pd.DataFrame, htf_df: pd.DataFrame | None = None, *, swing_len: int = 5,
            zone_tol_atr: float = 0.5, max_zones: int = 4, fib_thresh_atr: float = 3.0,
            intraday: bool = False, liq_per_side: int = 3) -> Analysis:
    if len(df) < 30:
        raise ValueError("Need at least 30 candles to analyse.")
    swings, zones, htf_zones = find_zones(df, htf_df, swing_len, zone_tol_atr, max_zones)
    liq = relevant_liquidity(df, equal_levels(df, swings), per_side=liq_per_side) + period_levels(df, intraday)
    fib = auto_fib(df, fib_thresh_atr)
    structure = structure_trend(swings)
    pats = detect_patterns(df)
    tag_patterns_at_zones(df, pats, zones + htf_zones)
    setups = grade_setups(df, pats, zones + htf_zones, structure)
    a_val = float(adx(df).iloc[-1])
    c = df["Close"]
    return Analysis(
        price=float(c.iloc[-1]),
        change_pct=float((c.iloc[-1] / c.iloc[-2] - 1) * 100),
        atr=float(atr(df).iloc[-1]),
        adx=a_val,
        rsi=float(rsi(c).iloc[-1]),
        regime=regime(a_val),
        structure=structure,
        trend_score=trend_score(df, structure),
        swings=swings, zones=zones, htf_zones=htf_zones, liquidity=liq, fib=fib,
        patterns=pats, setups=setups,
        ema={n: ema(c, n) for n in (20, 50, 200)},
    )
