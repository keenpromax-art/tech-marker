"""Settings, timeframes and watchlists."""

# Timeframes. "base" is what Yahoo Finance serves natively; "every" > 1 means we
# build the candle ourselves by combining that many base candles, with buckets
# starting at each session's first candle (so 45m on NSE starts at 9:15).
# Yahoo limits: 1m about the last 7 days per request (30 days total); other
# intraday intervals about the last 60 days; 1h about 730 days.
TIMEFRAMES = {
    "1 min":   dict(base="1m",  period="5d",   every=1, htf="15 min", intraday=True),
    "2 min":   dict(base="2m",  period="30d",  every=1, htf="15 min", intraday=True),
    "5 min":   dict(base="5m",  period="30d",  every=1, htf="1 hour", intraday=True),
    "10 min":  dict(base="5m",  period="60d",  every=2, htf="1 hour", intraday=True),
    "15 min":  dict(base="15m", period="60d",  every=1, htf="1 hour", intraday=True),
    "30 min":  dict(base="30m", period="60d",  every=1, htf="4 hour", intraday=True),
    "45 min":  dict(base="15m", period="60d",  every=3, htf="4 hour", intraday=True),
    "1 hour":  dict(base="1h",  period="730d", every=1, htf="Daily",  intraday=True),
    "90 min":  dict(base="90m", period="60d",  every=1, htf="Daily",  intraday=True),
    "2 hour":  dict(base="1h",  period="730d", every=2, htf="Daily",  intraday=True),
    "4 hour":  dict(base="1h",  period="730d", every=4, htf="Daily",  intraday=True),
    "Daily":   dict(base="1d",  period="5y",   every=1, htf="Weekly", intraday=False),
    "Weekly":  dict(base="1wk", period="max",  every=1, htf="Monthly", intraday=False),
    "Monthly": dict(base="1mo", period="max",  every=1, htf=None,     intraday=False),
}
DEFAULT_TF = "Daily"

# How long a fetch stays cached (seconds). Intraday refreshes faster.
CACHE_TTL = {"1m": 50, "2m": 50, "5m": 50, "15m": 50, "30m": 60, "90m": 120, "1h": 120,
             "1d": 600, "1wk": 1800, "1mo": 3600}

QUICK_PICKS = {
    "Nifty 50 index": "^NSEI",
    "Bank Nifty index": "^NSEBANK",
    "Reliance (NSE)": "RELIANCE.NS",
    "TCS (NSE)": "TCS.NS",
    "HDFC Bank (NSE)": "HDFCBANK.NS",
    "Infosys (NSE)": "INFY.NS",
    "Apple (US)": "AAPL",
    "Nvidia (US)": "NVDA",
    "Gold futures": "GC=F",
    "Bitcoin (USD)": "BTC-USD",
    "USD/INR": "INR=X",
}

# Editable watchlists for the scanner. Index memberships change, so treat
# these as starting points and edit them freely.
WATCHLISTS = {
    "NSE large caps (sample)": [
        "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS", "SBIN.NS",
        "BHARTIARTL.NS", "ITC.NS", "LT.NS", "KOTAKBANK.NS", "AXISBANK.NS", "HINDUNILVR.NS",
        "BAJFINANCE.NS", "MARUTI.NS", "SUNPHARMA.NS", "TITAN.NS", "ULTRACEMCO.NS", "NTPC.NS",
        "POWERGRID.NS", "ONGC.NS", "TATASTEEL.NS", "JSWSTEEL.NS", "HCLTECH.NS", "WIPRO.NS",
        "TECHM.NS", "ASIANPAINT.NS", "NESTLEIND.NS", "COALINDIA.NS", "M&M.NS", "ADANIPORTS.NS",
    ],
    "Agri-linked NSE (sample)": [
        "UPL.NS", "PIIND.NS", "CHAMBLFERT.NS", "COROMANDEL.NS", "RALLIS.NS", "DHANUKA.NS",
        "KRBL.NS", "LTFOODS.NS", "BALRAMCHIN.NS", "EIDPARRY.NS", "GODREJAGRO.NS", "ITC.NS",
    ],
    "US mega caps": ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA"],
    "Global indices": ["^NSEI", "^NSEBANK", "^BSESN", "^GSPC", "^IXIC", "^DJI", "^FTSE", "^N225"],
}

DISCLAIMER = ("Educational tool, not financial advice. Yahoo Finance data comes through the "
              "unofficial yfinance library, can be delayed, and may break or be rate-limited.")
