"""Price data from Yahoo Finance (free, ~15 min delayed for NSE/BSE).

Set the environment variable TRADER_DEMO=1 to run on synthetic data (no internet needed).
"""
from __future__ import annotations

import hashlib
import logging
import os
import pickle
import time

import numpy as np
import pandas as pd

from . import config

log = logging.getLogger(__name__)
IST = "Asia/Kolkata"


def demo_mode() -> bool:
    return os.environ.get("TRADER_DEMO", "0") == "1"


def yahoo_ticker(symbol: str, exchange: str) -> str:
    if symbol.startswith("^") or symbol.endswith((".NS", ".BO")):
        return symbol          # indices and already-suffixed tickers pass through
    return f"{symbol}{config.EXCHANGE_SUFFIX[exchange]}"


# ---------------------------------------------------------------- disk cache
def _cache_get(key: str, ttl_min: int):
    p = config.CACHE_DIR / (hashlib.md5(key.encode()).hexdigest() + ".pkl")
    if p.exists() and (time.time() - p.stat().st_mtime) < ttl_min * 60:
        try:
            with open(p, "rb") as f:
                return pickle.load(f)
        except Exception:
            return None
    return None


def _cache_put(key: str, value):
    p = config.CACHE_DIR / (hashlib.md5(key.encode()).hexdigest() + ".pkl")
    with open(p, "wb") as f:
        pickle.dump(value, f)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=str.lower)
    keep = [c for c in ["open", "high", "low", "close", "volume"] if c in df.columns]
    df = df[keep].dropna(subset=["close"])
    df = df[df["close"] > 0]
    return df


# ---------------------------------------------------------------- daily bars
def fetch_daily(symbols: list[str], exchange: str = "NSE", period: str = "2y",
                ttl_min: int = config.CACHE_TTL_MIN) -> dict[str, pd.DataFrame]:
    """Returns {symbol: OHLCV DataFrame indexed by date}. Benchmark symbols like ^NSEI pass through."""
    if demo_mode():
        n = {"3mo": 70, "1y": 260, "2y": 500, "5y": 1250}.get(period, 500)
        return {s: synthetic_daily(s, n) for s in symbols}

    key = f"daily|{exchange}|{period}|{','.join(sorted(symbols))}"
    cached = _cache_get(key, ttl_min)
    if cached is not None:
        return cached

    import yfinance as yf
    tickers = {yahoo_ticker(s, exchange): s for s in symbols}
    out: dict[str, pd.DataFrame] = {}
    chunk = 50
    tlist = list(tickers)
    for i in range(0, len(tlist), chunk):
        batch = tlist[i:i + chunk]
        try:
            raw = yf.download(batch, period=period, interval="1d", group_by="ticker",
                              auto_adjust=True, threads=True, progress=False)
        except Exception as e:
            log.warning("Download failed for batch %s: %s", i, e)
            continue
        for t in batch:
            try:
                if isinstance(raw.columns, pd.MultiIndex):
                    if t not in raw.columns.get_level_values(0):
                        continue
                    df = raw[t].copy()
                else:
                    df = raw.copy()
                df = _clean(df)
                if len(df) > 30:
                    df.index = pd.to_datetime(df.index).tz_localize(None)
                    out[tickers[t]] = df
            except Exception as e:
                log.warning("Parse failed %s: %s", t, e)
    _cache_put(key, out)
    return out


# ---------------------------------------------------------------- intraday bars
def fetch_intraday(symbol: str, exchange: str = "NSE", interval: str = "15m",
                   period: str = "60d", ttl_min: int = 10) -> pd.DataFrame:
    """Intraday bars in IST. Yahoo allows up to 60 days for 5m/15m bars."""
    if demo_mode():
        return synthetic_intraday(symbol)
    key = f"intra|{exchange}|{symbol}|{interval}|{period}"
    cached = _cache_get(key, ttl_min)
    if cached is not None:
        return cached
    import yfinance as yf
    try:
        df = yf.Ticker(yahoo_ticker(symbol, exchange)).history(period=period, interval=interval,
                                                               auto_adjust=True)
    except Exception as e:
        log.warning("Intraday failed %s: %s", symbol, e)
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    df = _clean(df)
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx
    df.index = idx.tz_convert(IST)
    # keep regular session only
    t = df.index.strftime("%H:%M")
    df = df[(t >= config.MARKET_OPEN) & (t < config.MARKET_CLOSE)]
    _cache_put(key, df)
    return df


# ---------------------------------------------------------------- synthetic data (demo / tests)
def _seed(s: str) -> int:
    return int(hashlib.md5(s.encode()).hexdigest()[:8], 16)


def synthetic_daily(symbol: str, n: int = 500) -> pd.DataFrame:
    rng = np.random.default_rng(_seed(symbol))
    drift = rng.normal(0.0004, 0.0008)
    vol = rng.uniform(0.01, 0.025)
    rets = rng.normal(drift, vol, n)
    # add a few trending regimes so some names look strong
    rets[-60:] += rng.normal(0.0015 if rng.random() > 0.5 else -0.001, 0.0005)
    base = 10000 if symbol.startswith("^") else rng.uniform(100, 4000)
    close = base * np.exp(np.cumsum(rets))
    open_ = close * (1 + rng.normal(0, vol / 3, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    volume = rng.lognormal(14, 0.4, n) * (1 + 0.5 * (np.abs(rets) / vol))
    end = pd.Timestamp.today().normalize()
    idx = pd.bdate_range(end=end, periods=n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume}, index=idx)


def synthetic_intraday(symbol: str, days: int = 40) -> pd.DataFrame:
    rng = np.random.default_rng(_seed(symbol) + 7)
    times = pd.date_range("09:15", "15:15", freq="15min").strftime("%H:%M")
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    rows, price = [], rng.uniform(100, 4000)
    for d in dates:
        for i, t in enumerate(times):
            v = 0.006 if i < 2 else (0.003 if i < 6 else 0.002)  # open is more volatile
            r = rng.normal(0, v)
            o = price
            c = price * (1 + r)
            h = max(o, c) * (1 + abs(rng.normal(0, v / 2)))
            lo = min(o, c) * (1 - abs(rng.normal(0, v / 2)))
            ts = pd.Timestamp(f"{d.date()} {t}").tz_localize(IST)
            rows.append((ts, o, h, lo, c, rng.lognormal(11, 0.5) * (2 if i < 2 or i > 22 else 1)))
            price = c
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).set_index("ts")
    return df


# ---------------------------------------------------------------- live quotes (CMP)
def nse_quote_url(symbol: str) -> str:
    from urllib.parse import quote
    return f"https://www.nseindia.com/get-quotes/equity?symbol={quote(symbol, safe='')}"


def market_is_open(now: pd.Timestamp | None = None) -> bool:
    now = now or pd.Timestamp.now(tz=IST)
    t = now.strftime("%H:%M")
    return now.weekday() < 5 and config.MARKET_OPEN <= t < config.MARKET_CLOSE


def split_partial_session(daily: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """During market hours Yahoo's last daily bar is today's unfinished candle. Drop it so scores and
    trade plans are always based on the last COMPLETED session (they don't drift during the day)."""
    now = pd.Timestamp.now(tz=IST)
    if not market_is_open(now) or demo_mode():
        return daily
    today = pd.Timestamp(now.date())
    return {s: (d.iloc[:-1] if len(d) and d.index[-1].normalize() == today else d) for s, d in daily.items()}


def fetch_quotes(symbols: list[str], exchange: str = "NSE", ttl_sec: int = 60) -> pd.DataFrame:
    """Latest traded price per symbol (Yahoo, ~15 min delayed for NSE/BSE).
    Returns DataFrame[symbol, cmp, prev_close, day_chg_pct, quote_time]."""
    cols = ["symbol", "cmp", "prev_close", "day_chg_pct", "quote_time"]
    if not symbols:
        return pd.DataFrame(columns=cols)
    if demo_mode():
        rows = []
        for s in symbols:
            d = synthetic_daily(s)
            prev = float(d["close"].iloc[-1])
            jitter = np.random.default_rng(_seed(s) + int(time.time() // 60)).normal(0, 0.006)
            cmp_ = prev * (1 + jitter)
            rows.append((s, round(cmp_, 2), round(prev, 2), round(100 * (cmp_ / prev - 1), 2),
                         pd.Timestamp.now(tz=IST).strftime("%H:%M")))
        return pd.DataFrame(rows, columns=cols)

    key = f"quotes|{exchange}|{','.join(sorted(symbols))}"
    cached = _cache_get(key, ttl_sec / 60)
    if cached is not None:
        return cached
    import yfinance as yf
    tickers = {yahoo_ticker(s, exchange): s for s in symbols}
    rows = []
    tlist = list(tickers)
    for i in range(0, len(tlist), 100):
        batch = tlist[i:i + 100]
        try:
            # 5 days of daily bars give the previous close; 1-minute bars give the latest price
            daily = yf.download(batch, period="5d", interval="1d", group_by="ticker", auto_adjust=False,
                                threads=True, progress=False)
            intra = yf.download(batch, period="1d", interval="1m", group_by="ticker", auto_adjust=False,
                                threads=True, progress=False, prepost=False)
        except Exception as e:
            log.warning("Quote download failed: %s", e)
            continue
        today = pd.Timestamp.now(tz=IST).normalize().tz_localize(None)
        for t in batch:
            try:
                d = _clean(daily[t] if isinstance(daily.columns, pd.MultiIndex) else daily)
                m = _clean(intra[t] if isinstance(intra.columns, pd.MultiIndex) else intra)
                if d.empty:
                    continue
                d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
                if not m.empty:
                    last_ts = pd.to_datetime(m.index[-1])
                    last_ts = last_ts.tz_localize("UTC") if last_ts.tzinfo is None else last_ts
                    cmp_, qt = float(m["close"].iloc[-1]), last_ts.tz_convert(IST)
                else:
                    cmp_, qt = float(d["close"].iloc[-1]), pd.Timestamp(d.index[-1]).tz_localize(IST)
                # previous close = last completed session before the price's own date
                prior = d[d.index < pd.Timestamp(qt.date())]
                prev = float(prior["close"].iloc[-1]) if len(prior) else float(d["close"].iloc[-1])
                rows.append((tickers[t], round(cmp_, 2), round(prev, 2), round(100 * (cmp_ / prev - 1), 2),
                             qt.strftime("%d %b %H:%M") if qt.normalize().tz_localize(None) != today
                             else qt.strftime("%H:%M")))
            except Exception as e:
                log.warning("Quote parse failed %s: %s", t, e)
    out = pd.DataFrame(rows, columns=cols)
    _cache_put(key, out)
    return out
