"""Technical indicators (pure pandas, no TA-Lib needed)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def macd(close: pd.Series, fast=12, slow=26, signal=9):
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def adx(df: pd.DataFrame, n: int = 14):
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    pdi = 100 * plus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    mdi = 100 * minus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean(), pdi, mdi


def bollinger(close: pd.Series, n=20, k=2.0):
    m = close.rolling(n).mean()
    sd = close.rolling(n).std()
    return m + k * sd, m, m - k * sd


def vwap_intraday(df: pd.DataFrame) -> pd.Series:
    """Session VWAP that resets each day."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = df.index.date
    pv = (tp * df["volume"]).groupby(day).cumsum()
    vv = df["volume"].groupby(day).cumsum()
    return pv / vv


def add_all(df: pd.DataFrame, bench_close: pd.Series | None = None) -> pd.DataFrame:
    """Feature frame for one stock's daily bars."""
    f = df.copy()
    c, h, l, v = f["close"], f["high"], f["low"], f["volume"]
    f["ema20"], f["ema50"], f["ema200"] = ema(c, 20), ema(c, 50), ema(c, 200)
    f["rsi"] = rsi(c)
    f["macd"], f["macd_sig"], f["macd_hist"] = macd(c)
    f["atr"] = atr(f)
    f["adx"], f["pdi"], f["mdi"] = adx(f)
    f["bb_up"], f["bb_mid"], f["bb_lo"] = bollinger(c)
    f["vol_ratio"] = v.rolling(5).mean() / v.rolling(50).mean()
    f["traded_value_cr"] = (c * v).rolling(20).mean() / 1e7
    f["hi20_prev"] = h.shift(1).rolling(20).max()
    f["hi252"] = h.rolling(252, min_periods=120).max()
    f["low5"] = l.rolling(5).min()
    f["ret20"], f["ret60"] = c.pct_change(20), c.pct_change(60)
    f["ema20_slope"] = f["ema20"].pct_change(5)
    f["ext_atr"] = (c - f["ema20"]) / f["atr"]
    f["atr_pct"] = f["atr"] / c
    if bench_close is not None and len(bench_close):
        b = bench_close.reindex(f.index).ffill()
        f["rs20"] = f["ret20"] - b.pct_change(20)
        f["rs60"] = f["ret60"] - b.pct_change(60)
    else:
        f["rs20"], f["rs60"] = f["ret20"], f["ret60"]
    return f
