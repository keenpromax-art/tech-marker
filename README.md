# Auto TA Chart

A Streamlit app that pulls candles for **any Yahoo Finance symbol** (NSE, BSE,
US, global indices, commodities, FX, crypto) and automatically marks:

- **Support / resistance zones**, scored 0–100, with role-flip (⇄) detection
- **Higher-timeframe zones** overlaid on the chart, with ★ where they line up
- **Liquidity pools**: equal highs (BSL) / equal lows (SSL), plus **sweep** detection
- **Liquidity points**: a dot on each candle that formed a level where liquidity is still resting
- **Buy / sell points**: BUY / SELL arrows from the graded setups (finished ones turn grey), entry / stop / target
  lines for the newest live one, and tags on the nearest buy area (support) and sell area (resistance).
  Grade C setups stay hidden unless you switch them on
- **Previous day / week / month highs and lows**
- **Auto Fibonacci** on the latest meaningful swing, with the 50–61.8% golden pocket shaded
- **Candlestick patterns** (engulfing, hammer, shooting star, stars, doji…), flagged when they form at a zone
- **Volume profile** (POC + 70% value area) shaded on the chart's right edge, and session-reset **VWAP**
- **Fair value gaps + order blocks**: unfilled 3-candle imbalances and live swing-candle blocks, with a listing tab
- **Graded setups** (A+ / A / B / C) with entry, stop, target and R:R
- **Trend score** (−100…+100), market structure (HH/HL/LH/LL) and regime (ADX)
- **Plain-English summary card** above the chart: bias, nearest zones, live setup and Fib context
- **Trade planner** with position sizing (capital × risk % ÷ stop distance, lot sizes supported)
- **Watchlist scanner** that ranks many symbols at once
- **Watchlist heatmap** page: change (%) or trend score across timeframes for a whole watchlist
- **Signal backtest** that replays past candles and shows how often BUY / SELL signals reached target or stop
- **Live refresh** (every 15 s to 5 min) that keeps your zoom
- **Snapshot export**: one self-contained HTML file you can open or share offline

The chart is TradingView's open-source **Lightweight Charts**, bundled in `assets/`, so no CDN is needed.

## Run it

```bash
cd ta_app
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Your browser opens at http://localhost:8501. Use the **Scanner** page from the sidebar to rank a watchlist,
or **Heatmap** to compare watchlist symbols across timeframes.

No internet? Switch on **Demo data (offline)** in the sidebar.

## Symbols

| Market | Example |
|---|---|
| NSE stock | `RELIANCE.NS`, `TCS.NS`, `M&M.NS` |
| BSE stock | `RELIANCE.BO` |
| Nifty / Bank Nifty | `^NSEI`, `^NSEBANK` |
| Sensex | `^BSESN` |
| US stock / index | `AAPL`, `^GSPC` |
| Japan / UK | `7203.T`, `HSBA.L` |
| Gold / crude futures | `GC=F`, `CL=F` |
| Crypto | `BTC-USD` |
| FX | `INR=X` (USD/INR) |

## Timeframes

1m, 2m, 5m, **10m**, 15m, 30m, **45m**, 1h, 90m, **2h**, **4h**, Daily, Weekly, Monthly.

The ones in bold aren't served by Yahoo, so the app builds them by combining
smaller candles (10m = 2×5m, 45m = 3×15m, 2h/4h = 2/4×1h). Each day's buckets start at
that day's first candle, so 45m candles on NSE begin at 9:15, 10:00, 10:45…

Yahoo's history limits: 1m covers about the last 7 days; other intraday timeframes about 60 days;
1h about 730 days; daily and above, many years.

## How the levels are found

| Feature | Method |
|---|---|
| Swing points | Fractal pivots: highest high / lowest low of N bars on each side (sidebar: *Swing sensitivity*) |
| Zones | Swing points within *Zone width × ATR* of each other are clustered. Score = touches 40% + average reaction (ATRs) 30% + recency 20% + volume 10%; +10 for higher-timeframe overlap. Crowded zones (<1 ATR apart) are reduced to the strongest one |
| Liquidity | ≥2 swing highs (lows) within 0.15 ATR = equal highs (lows). **Swept** = a wick through the level that closes back inside; **taken** = a close beyond it, even if it was swept earlier |
| Fibonacci | ATR-based zigzag. If price is pulling back inside the last completed leg, that leg is measured; otherwise the leg still in progress is |
| Patterns | Rule-based shapes relative to ATR, with trend context (hammer vs hanging man, etc.) |
| Grades | With trend + right kind of zone + R:R ≥ 2 → A (A+ if volume and R:R ≥ 3 also agree). Counter-trend → B. Wrong zone or R:R < 2 → C |

All analysis lives in `levels.py` (pure pandas/numpy, no Streamlit), so you can reuse it in notebooks or other apps.

## Backtest

Open **Backtest** from the sidebar, pick symbols and a timeframe, and run it. For each past candle the app works out
the zones, trend and grade from candles up to that point only, so no signal can see the future. It then follows each signal:

- **Entry** must be reached within 15 candles (the chart drops signals after that). If the stop level is passed first, the
  signal is cancelled and not counted.
- **Target or stop**, whichever comes first. If one candle touches both, the stop is assumed. After a gap the
  trade fills at the open, so a loss can be larger than planned.
- **R** is the amount risked between entry and stop: +2R means twice the risk was gained. The cost setting
  (default 0.2% of price for in and out together, an assumption) is taken off every trade.
- **Needed to break even** is the hit rate at which those wins and losses cancel out. Compare it with **Reached target**.

It uses the default detection settings and the grade each signal had when it first appeared; the chart may regrade
a signal later as zones change. Signals without a target are skipped. Trades in several stocks on the same day tend to move
together, so the evidence is weaker than the number of trades suggests.

## Project layout

```
ta_app/
├── app.py              # main chart page
├── pages/1_Scanner.py  # watchlist scanner
├── pages/2_Backtest.py # signal backtest page
├── pages/3_Heatmap.py  # multi-timeframe watchlist heatmap
├── backtest.py         # replays past candles and scores the signals
├── levels.py           # analysis engine (zones, liquidity, fib, patterns, FVG/OB, profile, VWAP, sizing)
├── summary.py          # plain-English readout of an Analysis
├── ui.py               # shared dashboard CSS (cards, header, tabs)
├── chart.py            # builds the Lightweight Charts HTML
├── data.py             # yfinance fetch, timeframe building, demo data
├── services.py         # Streamlit caching wrappers
├── config.py           # timeframes, quick picks, watchlists
├── assets/             # bundled Lightweight Charts library + licence
├── tests/              # pytest: engine + full app runs on every timeframe
└── .streamlit/config.toml
```

Run the tests with `python -m pytest -q`.

## Deploying (optional)

1. Push this folder to a GitHub repo.
2. On https://share.streamlit.io create an app pointing at `app.py`.
3. Share the link. Note that Yahoo sometimes rate-limits shared cloud servers, so if data fails
   there, running locally is the reliable option.

## Limits

- "Live" means re-fetching every N seconds. Yahoo data can be delayed depending on the exchange. Fine for
  swing and positional work, not for scalping.
- `yfinance` is an unofficial wrapper and can break or be rate-limited; Yahoo's terms are for personal use.
- Automatic levels are a starting point, not a signal. Use them with the checklist and the risk rules.
- Educational tool, not financial advice.

## Ideas for next versions

Telegram/email alerts at zones · chart-pattern
detection (double tops, flags) · RSI/MACD divergence finder · zone reliability stats ·
LLM plain-English summary · agri-linked stock overlays with crop data.
