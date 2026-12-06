"""Composite score (0-100) and trade plans.

Score components (max points):
  Trend            25  price/EMA alignment (20 > 50 > 200) and rising EMA20
  Momentum         20  RSI in the 55-70 'sweet spot', MACD histogram positive & rising
  Relative strength 20 20d/60d return vs the index, ranked across the universe
  Breakout         15  closing above the prior 20-day high / near the 52-week high
  Volume           10  5-day volume vs 50-day average
  Trend strength   10  ADX > 25 with +DI above -DI
Penalties: over-extended above EMA20, very volatile, RSI > 78.
News sentiment adds/subtracts up to 5; results/events in the next few days subtract 5.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import config
from .indicators import add_all


def technical_points(f: pd.DataFrame) -> pd.DataFrame:
    """Per-date points for one stock (everything except cross-sectional RS)."""
    p = pd.DataFrame(index=f.index)
    c = f["close"]
    p["trend"] = (5 * (c > f["ema20"]) + 5 * (f["ema20"] > f["ema50"]) + 5 * (f["ema50"] > f["ema200"])
                  + 5 * (c > f["ema200"]) + 5 * (f["ema20_slope"] > 0)).astype(float)
    r = f["rsi"]
    rsi_pts = np.select([(r >= 55) & (r <= 70), ((r >= 50) & (r < 55)) | ((r > 70) & (r <= 75))], [10, 6], 0)
    hist = f["macd_hist"]
    p["momentum"] = rsi_pts + 5 * (hist > 0) + 5 * (hist > hist.shift(1))
    p["breakout"] = (np.select([c >= f["hi20_prev"], c >= 0.98 * f["hi20_prev"]], [10, 5], 0)
                     + 5 * (c >= 0.97 * f["hi252"]))
    vr = f["vol_ratio"]
    p["volume"] = np.select([vr > 1.5, vr > 1.2, vr > 1.0], [10, 7, 4], 0)
    p["strength"] = np.select([(f["adx"] > 25) & (f["pdi"] > f["mdi"]), (f["adx"] > 20) & (f["pdi"] > f["mdi"])],
                              [10, 5], 0)
    p["penalty"] = (-10 * (f["ext_atr"] > 2.5) - 5 * (f["atr_pct"] > config.MAX_ATR_PCT) - 5 * (r > 78)).astype(float)
    return p.fillna(0)


def build_panel(daily: dict[str, pd.DataFrame], bench: pd.DataFrame | None):
    """Features + points for every stock, plus cross-sectional RS points.
    Returns (features dict, points dict, total score DataFrame [dates x symbols])."""
    bclose = bench["close"] if bench is not None and not bench.empty else None
    feats, pts = {}, {}
    for s, df in daily.items():
        if df is None or len(df) < 60:
            continue
        f = add_all(df, bclose)
        feats[s] = f
        pts[s] = technical_points(f)
    if not feats:
        return feats, pts, pd.DataFrame()
    rs = pd.DataFrame({s: 0.5 * f["rs20"] + 0.5 * f["rs60"] for s, f in feats.items()})
    rs_pts = (rs.rank(axis=1, pct=True) * 20).fillna(0)
    total = {}
    for s, p in pts.items():
        p["rel_strength"] = rs_pts[s].reindex(p.index).fillna(0)
        total[s] = p[["trend", "momentum", "rel_strength", "breakout", "volume", "strength", "penalty"]].sum(axis=1)
    return feats, pts, pd.DataFrame(total).clip(lower=0, upper=100)


def setup_type(f_row: pd.Series) -> str:
    c = f_row["close"]
    if c >= f_row["hi20_prev"] * 0.99:
        return "Breakout"
    if c > f_row["ema50"] and abs(c - f_row["ema20"]) <= f_row["atr"]:
        return "Pullback to EMA20"
    return "Momentum"


def trade_plan(f_row: pd.Series, capital: float, risk_pct: float) -> dict:
    """Swing plan for the NEXT session based on the last daily bar."""
    a = f_row["atr"]
    trigger = f_row["high"] * (1 + config.ENTRY_BUFFER_PCT)
    zone_hi = trigger + config.MAX_CHASE_ATR * a
    stop = trigger - config.ATR_STOP_MULT * a
    swing_low = f_row["low5"] - 0.1 * a
    if stop < swing_low <= trigger - 0.8 * a:  # tighter structural stop if it is still sensible
        stop = swing_low
    risk_ps = trigger - stop
    qty = int(math.floor(capital * risk_pct / 100 / risk_ps)) if risk_ps > 0 else 0
    qty = min(qty, int(capital // trigger)) if trigger > 0 else 0   # no leverage
    return {
        "setup": setup_type(f_row),
        "entry_trigger": round(trigger, 2),
        "entry_zone": f"{trigger:,.2f} - {zone_hi:,.2f}",
        "zone_high": round(zone_hi, 2),
        "stop": round(stop, 2),
        "t1": round(trigger + config.T1_R * risk_ps, 2),
        "t2": round(trigger + config.T2_R * risk_ps, 2),
        "risk_per_share": round(risk_ps, 2),
        "qty": qty,
        "capital_needed": round(qty * trigger, 0),
        "risk_rs": round(qty * risk_ps, 0),
    }


def reasons(f_row: pd.Series, p_row: pd.Series) -> list[str]:
    out = []
    c = f_row["close"]
    if p_row["trend"] >= 20:
        out.append("Strong uptrend: price above EMA20/50/200 and EMAs stacked bullishly")
    elif p_row["trend"] >= 10:
        out.append("Partial uptrend (some EMAs aligned)")
    if 55 <= f_row["rsi"] <= 70:
        out.append(f"RSI {f_row['rsi']:.0f} - healthy momentum, not overbought")
    elif f_row["rsi"] > 75:
        out.append(f"RSI {f_row['rsi']:.0f} - overbought, expect pullbacks")
    if f_row["macd_hist"] > 0:
        out.append("MACD histogram positive" + (" and rising" if p_row["momentum"] >= 15 else ""))
    if p_row["rel_strength"] >= 15:
        out.append(f"Outperforming the index (top {max(1, 100 - p_row['rel_strength'] * 5):.0f}% of universe)")
    if c >= f_row["hi20_prev"]:
        out.append("Closed above its 20-day high (breakout)")
    if c >= 0.97 * f_row["hi252"]:
        out.append("Within 3% of its 52-week high")
    if f_row["vol_ratio"] > 1.2:
        out.append(f"Volume {f_row['vol_ratio']:.1f}x its 50-day average - institutional interest")
    if f_row["adx"] > 25 and f_row["pdi"] > f_row["mdi"]:
        out.append(f"ADX {f_row['adx']:.0f} - trend has strength")
    if f_row["ext_atr"] > 2.5:
        out.append("Warning: stretched far above EMA20 - wait for a dip")
    return out


def market_regime(bench: pd.DataFrame | None, feats: dict[str, pd.DataFrame]) -> dict:
    """Is the overall market supportive of long trades?"""
    out = {"label": "Unknown", "breadth": np.nan, "detail": ""}
    if feats:
        last = [f.iloc[-1] for f in feats.values()]
        out["breadth"] = 100 * np.mean([r["close"] > r["ema50"] for r in last if pd.notna(r["ema50"])])
    if bench is None or bench.empty or len(bench) < 200:
        return out
    f = add_all(bench)
    r = f.iloc[-1]
    above50, above200 = r["close"] > r["ema50"], r["close"] > r["ema200"]
    if above50 and above200 and out["breadth"] >= 55:
        out["label"] = "Bullish"
    elif not above50 and not above200 and out["breadth"] < 40:
        out["label"] = "Bearish"
    else:
        out["label"] = "Choppy"
    out["detail"] = (f"Index {'above' if above50 else 'below'} 50-DMA and {'above' if above200 else 'below'} 200-DMA; "
                     f"{out['breadth']:.0f}% of stocks above their 50-DMA")
    out["index_close"], out["index_chg"] = r["close"], f["close"].pct_change().iloc[-1]
    return out


def rank_today(feats, pts, total, universe: pd.DataFrame, capital: float, risk_pct: float,
               sentiment: dict[str, float] | None = None, flags: dict[str, list[str]] | None = None,
               smart: pd.DataFrame | None = None, include_smart: bool = True,
               base_override: dict[str, float] | None = None, ai: pd.DataFrame | None = None) -> pd.DataFrame:
    """Latest-day ranking table for the whole universe."""
    meta = universe.set_index("symbol")
    rows = []
    for s, f in feats.items():
        fr, pr = f.iloc[-1], pts[s].iloc[-1]
        if pd.isna(fr["atr"]) or fr["atr"] <= 0:
            continue
        classic = float(total[s].iloc[-1])
        score = float(base_override.get(s, 0.0)) if base_override is not None else classic
        sent = (sentiment or {}).get(s, 0.0)
        fl = (flags or {}).get(s, [])
        adj = 5 * sent - (5 if any("Results" in x for x in fl) else 0)
        sm_pts, sm_sig = 0.0, "-"
        if smart is not None and s in smart.index:
            sm_pts = float(smart.at[s, "smart_money"]) if pd.notna(smart.at[s, "smart_money"]) else 0.0
            sm_sig = smart.at[s, "smart_signal"]
        if include_smart:
            adj += sm_pts
        plan = trade_plan(fr, capital, risk_pct)
        rows.append({
            "symbol": s,
            "company": meta["company"].get(s, s) if s in meta.index else s,
            "sector": meta["sector"].get(s, "-") if s in meta.index else "-",
            "close": round(fr["close"], 2),
            "chg_%": round(100 * f["close"].pct_change().iloc[-1], 2),
            "score": round(min(100, max(0, score + adj)), 1),
            "tech_score": round(score, 1),
            "classic_score": round(classic, 1),
            "ai_expected_r": round(float(ai.at[s, "pred_r"]), 2) if ai is not None and s in ai.index else np.nan,
            "ai_win_prob": round(100 * float(ai.at[s, "p_win"]), 0) if ai is not None and s in ai.index else np.nan,
            "news_sentiment": round(sent, 2),
            "events": "; ".join(fl),
            "rsi": round(fr["rsi"], 1),
            "adx": round(fr["adx"], 1),
            "vol_ratio": round(fr["vol_ratio"], 2),
            "atr_%": round(100 * fr["atr_pct"], 2),
            "traded_value_cr": round(fr["traded_value_cr"], 1),
            **{k: round(float(pr[k]), 1) for k in
               ["trend", "momentum", "rel_strength", "breakout", "volume", "strength", "penalty"]},
            **plan,
            "smart_money": sm_pts,
            "smart_signal": sm_sig,
            "why": (_ai_reason(ai, s) if base_override is not None else []) + reasons(fr, pr)
                   + ([f"Smart money: {sm_sig}"] if sm_sig not in ("-", "No clear institutional footprint") else []),
            "as_of": f.index[-1].date(),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.sort_values("score", ascending=False).reset_index(drop=True)


def _ai_reason(ai, s) -> list[str]:
    if ai is None or s not in ai.index:
        return []
    r = ai.loc[s]
    txt = f"AI model: expected {r['pred_r']:+.2f}R per trade, {100 * r['p_win']:.0f}% win probability"
    if r.get("ai_drivers"):
        txt += " - driven by " + "; ".join(r["ai_drivers"])
    return [txt]


def pick_top(ranked: pd.DataFrame, n: int = 10, min_score: float = config.DEFAULT_MIN_SCORE,
             max_per_sector: int = 3) -> pd.DataFrame:
    """Top-n with liquidity/volatility filters and sector diversification."""
    if ranked.empty:
        return ranked
    ok = ranked[(ranked["score"] >= min_score)
                & (ranked["traded_value_cr"] >= config.MIN_TRADED_VALUE_CR)
                & (ranked["atr_%"] <= 100 * config.MAX_ATR_PCT)
                & (ranked["qty"] > 0)]
    picks, per_sector = [], {}
    for _, r in ok.iterrows():
        sec = r["sector"]
        if sec != "-" and per_sector.get(sec, 0) >= max_per_sector:
            continue
        picks.append(r)
        per_sector[sec] = per_sector.get(sec, 0) + 1
        if len(picks) == n:
            break
    out = pd.DataFrame(picks).reset_index(drop=True)
    if not out.empty:
        out.insert(0, "rank", range(1, len(out) + 1))
    return out
