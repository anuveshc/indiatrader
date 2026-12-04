"""Sector analysis based on NSE's sectoral indices.

For every sectoral index (NIFTY Bank, IT, Auto, Pharma, FMCG, Metal, ...) we compute:
  * returns over 1 day / 1 week / 1 month / 3 months / 6 months / 1 year
  * relative strength vs NIFTY 50, trend (50/200-DMA), RSI
  * a sector score (same technical engine as for stocks)
  * rotation quadrant (Relative Rotation Graph): Leading / Weakening / Lagging / Improving
  * live snapshot from NSE when reachable: advances/declines, P/E
  * breadth inside your top-100 universe: how many of the sector's stocks are above their 50-DMA
"""
from __future__ import annotations

import logging
from urllib.parse import quote

import numpy as np
import pandas as pd

from .data import demo_mode, fetch_daily
from .indicators import add_all, ema
from .scoring import technical_points

log = logging.getLogger(__name__)

# name, Yahoo ticker candidates (first one that returns data is used), name used on NSE
SECTOR_INDICES = [
    ("NIFTY BANK", ["^NSEBANK"], "NIFTY BANK"),
    ("NIFTY PRIVATE BANK", ["NIFTY_PVT_BANK.NS", "^NIFTYPVTBANK"], "NIFTY PRIVATE BANK"),
    ("NIFTY PSU BANK", ["^CNXPSUBANK"], "NIFTY PSU BANK"),
    ("NIFTY FIN SERVICE", ["NIFTY_FIN_SERVICE.NS", "^CNXFIN"], "NIFTY FINANCIAL SERVICES"),
    ("NIFTY IT", ["^CNXIT"], "NIFTY IT"),
    ("NIFTY AUTO", ["^CNXAUTO"], "NIFTY AUTO"),
    ("NIFTY PHARMA", ["^CNXPHARMA"], "NIFTY PHARMA"),
    ("NIFTY HEALTHCARE", ["NIFTY_HEALTHCARE.NS", "^CNXHEALTH"], "NIFTY HEALTHCARE INDEX"),
    ("NIFTY FMCG", ["^CNXFMCG"], "NIFTY FMCG"),
    ("NIFTY METAL", ["^CNXMETAL"], "NIFTY METAL"),
    ("NIFTY REALTY", ["^CNXREALTY"], "NIFTY REALTY"),
    ("NIFTY ENERGY", ["^CNXENERGY"], "NIFTY ENERGY"),
    ("NIFTY OIL & GAS", ["NIFTY_OIL_AND_GAS.NS", "^CNXOILGAS"], "NIFTY OIL & GAS"),
    ("NIFTY MEDIA", ["^CNXMEDIA"], "NIFTY MEDIA"),
    ("NIFTY CONSUMER DURABLES", ["NIFTY_CONSR_DURBL.NS", "^CNXCONSDUR"], "NIFTY CONSUMER DURABLES"),
    ("NIFTY INFRA", ["^CNXINFRA"], "NIFTY INFRASTRUCTURE"),
    ("NIFTY CONSUMPTION", ["^CNXCONSUM"], "NIFTY INDIA CONSUMPTION"),
    ("NIFTY COMMODITIES", ["^CNXCMDT"], "NIFTY COMMODITIES"),
    ("NIFTY PSE", ["^CNXPSE"], "NIFTY PSE"),
    ("NIFTY SERVICES", ["^CNXSERVICE"], "NIFTY SERVICES SECTOR"),
    ("NIFTY MNC", ["^CNXMNC"], "NIFTY MNC"),
]
PERIODS = {"1D": 1, "1W": 5, "1M": 21, "3M": 63, "6M": 126, "1Y": 252}
QUADRANT_ICON = {"Leading": "🟢 Leading", "Weakening": "🟡 Weakening", "Lagging": "🔴 Lagging",
                 "Improving": "🔵 Improving"}

PSU_BANKS = {"SBIN", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "INDIANB", "BANKINDIA", "IOB", "UCOBANK",
             "CENTRALBK", "MAHABANK", "PSB"}


def nse_index_url(nse_name: str) -> str:
    return f"https://www.nseindia.com/market-data/live-equity-market?symbol={quote(nse_name)}"


def map_stock_to_sector(symbol: str, company: str, industry: str) -> str:
    """Nearest NSE sectoral index for a stock, based on NSE's industry classification."""
    ind, comp = str(industry).lower(), str(company).lower()
    if "financial" in ind:
        if symbol in PSU_BANKS:
            return "NIFTY PSU BANK"
        if " bank" in f" {comp}" and "finance" not in comp:
            return "NIFTY PRIVATE BANK"
        return "NIFTY FIN SERVICE"
    rules = [
        ("information technology", "NIFTY IT"), ("automobile", "NIFTY AUTO"), ("healthcare", "NIFTY HEALTHCARE"),
        ("pharma", "NIFTY PHARMA"), ("fast moving", "NIFTY FMCG"), ("fmcg", "NIFTY FMCG"),
        ("metal", "NIFTY METAL"), ("realty", "NIFTY REALTY"), ("oil", "NIFTY OIL & GAS"),
        ("power", "NIFTY ENERGY"), ("media", "NIFTY MEDIA"), ("consumer durables", "NIFTY CONSUMER DURABLES"),
        ("consumer services", "NIFTY CONSUMPTION"), ("telecom", "NIFTY INFRA"), ("construction", "NIFTY INFRA"),
        ("capital goods", "NIFTY INFRA"), ("chemical", "NIFTY COMMODITIES"), ("textile", "NIFTY CONSUMPTION"),
        ("services", "NIFTY SERVICES"), ("diversified", "NIFTY COMMODITIES"),
    ]
    for key, idx in rules:
        if key in ind:
            return idx
    return "-"


# ------------------------------------------------------------------ data
def fetch_sector_history(period: str = "2y") -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """Returns ({sector name: OHLCV}, {sector name: ticker used})."""
    all_tickers = sorted({t for _, cands, _ in SECTOR_INDICES for t in cands})
    raw = fetch_daily(all_tickers, "NSE", period=period)
    hist, used = {}, {}
    for name, cands, _ in SECTOR_INDICES:
        for t in cands:
            df = raw.get(t)
            if df is not None and len(df) > 60:
                hist[name], used[name] = df, t
                break
    return hist, used


def nse_snapshot() -> pd.DataFrame:
    """Live values for all NSE indices (advances/declines, P/E). Empty if NSE blocks the request."""
    cols = ["nse_name", "last", "pct_change", "advances", "declines", "pe"]
    if demo_mode():
        rng = np.random.default_rng(1)
        return pd.DataFrame([(n, np.nan, np.nan, int(rng.integers(2, 15)), int(rng.integers(1, 12)),
                              round(rng.uniform(12, 45), 1)) for _, _, n in SECTOR_INDICES], columns=cols)
    try:
        from .corporate import _nse_get, _nse_session
        js = _nse_get(_nse_session(), "/api/allIndices", {})
        rows = [(d.get("index"), d.get("last"), d.get("percentChange"), d.get("advances"), d.get("declines"),
                 d.get("pe")) for d in js.get("data", [])]
        df = pd.DataFrame(rows, columns=cols)
        for c in cols[1:]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        return df
    except Exception as e:
        log.warning("NSE allIndices unavailable: %s", e)
        return pd.DataFrame(columns=cols)


# ------------------------------------------------------------------ analytics
def rrg(close: pd.Series, bench: pd.Series, fast: int = 10, slow: int = 40, mom_lag: int = 10):
    """Simplified Relative Rotation Graph coordinates (100 = in line with the benchmark)."""
    b = bench.reindex(close.index).ffill()
    rs = close / b
    ratio = ema(100 * ema(rs, fast) / ema(rs, slow), 5)      # smoothed so the trails are readable
    mom = ema(100 * ratio / ratio.shift(mom_lag), 5)
    return ratio, mom


def quadrant(ratio: float, mom: float) -> str:
    if pd.isna(ratio) or pd.isna(mom):
        return "-"
    if ratio >= 100:
        return "Leading" if mom >= 100 else "Weakening"
    return "Improving" if mom >= 100 else "Lagging"


def analyse_sectors(hist: dict[str, pd.DataFrame], bench: pd.DataFrame | None,
                    ranked: pd.DataFrame | None = None, feats: dict | None = None,
                    picks: pd.DataFrame | None = None, snapshot: pd.DataFrame | None = None) -> dict:
    if not hist or bench is None or bench.empty:
        return {"table": pd.DataFrame(), "rrg": {}, "returns": pd.DataFrame()}
    bclose = bench["close"]
    nse_names = {n: nse for n, _, nse in SECTOR_INDICES}
    rows, rrg_tails, rets = [], {}, {}
    for name, df in hist.items():
        f = add_all(df, bclose)
        p = technical_points(f).iloc[-1]
        last = f.iloc[-1]
        c = f["close"]
        r = {k: 100 * (c.iloc[-1] / c.iloc[-1 - n] - 1) if len(c) > n else np.nan for k, n in PERIODS.items()}
        rets[name] = r
        ratio, mom = rrg(c, bclose)
        q = quadrant(ratio.iloc[-1], mom.iloc[-1])
        tail_idx = list(range(len(c) - 1, max(len(c) - 1 - 5 * 6, 0), -5))[::-1]  # weekly points, ~6 weeks
        rrg_tails[name] = pd.DataFrame({"ratio": ratio.iloc[tail_idx].values, "mom": mom.iloc[tail_idx].values},
                                       index=c.index[tail_idx])
        rows.append({
            "sector": name,
            "rotation": QUADRANT_ICON.get(q, q),
            "quadrant": q,
            "last": round(float(last["close"]), 2),
            **{f"{k} %": round(v, 2) for k, v in r.items()},
            "rs_3m": round(100 * float(last["rs60"]), 2) if pd.notna(last["rs60"]) else np.nan,
            "above_50dma": bool(last["close"] > last["ema50"]),
            "above_200dma": bool(last["close"] > last["ema200"]),
            "rsi": round(float(last["rsi"]), 1),
            "_tech": float(p[["trend", "momentum", "breakout", "strength", "penalty"]].sum()),
            "nse_name": nse_names[name],
            "nse": nse_index_url(nse_names[name]),
        })
    t = pd.DataFrame(rows)
    # relative strength points ranked across sectors, then scale to 0-100 (volume is not used for indices)
    rs_combo = t["rs_3m"].fillna(t["rs_3m"].median())
    t["score"] = ((t["_tech"] + 20 * rs_combo.rank(pct=True)) * 100 / 90).clip(0, 100).round(0)
    t["trend"] = np.select([t["above_50dma"] & t["above_200dma"], ~t["above_50dma"] & ~t["above_200dma"]],
                           ["Uptrend", "Downtrend"], "Mixed")
    t = t.drop(columns=["_tech", "above_50dma", "above_200dma"])

    if snapshot is not None and not snapshot.empty:
        t = t.merge(snapshot[["nse_name", "advances", "declines", "pe"]], on="nse_name", how="left")
    else:
        t["advances"], t["declines"], t["pe"] = np.nan, np.nan, np.nan

    # breadth inside the user's universe
    if ranked is not None and not ranked.empty:
        m = ranked[["symbol", "sector_index", "score"]].copy()
        if feats:
            m["above50"] = m["symbol"].map(lambda s: bool(feats[s]["close"].iloc[-1] > feats[s]["ema50"].iloc[-1])
                                           if s in feats else np.nan)
        pick_syms = set(picks["symbol"]) if picks is not None and not picks.empty else set()
        m["is_pick"] = m["symbol"].isin(pick_syms)
        g = m.groupby("sector_index")
        br = pd.DataFrame({
            "stocks_in_universe": g.size(),
            "pct_above_50dma": (100 * g["above50"].mean()).round(0) if "above50" in m else np.nan,
            "avg_stock_score": g["score"].mean().round(0),
            "top_picks": g["is_pick"].sum().astype(int),
            "best_stock": g.apply(lambda x: x.sort_values("score", ascending=False)["symbol"].iloc[0]),
        })
        t = t.merge(br, left_on="sector", right_index=True, how="left")
    t = t.sort_values("score", ascending=False).reset_index(drop=True)
    t.insert(0, "rank", range(1, len(t) + 1))
    returns = pd.DataFrame(rets).T.reindex(t["sector"])
    return {"table": t, "rrg": rrg_tails, "returns": returns}
