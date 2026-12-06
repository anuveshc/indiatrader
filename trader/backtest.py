"""Walk-forward backtest of the daily top-N rule on daily bars.

Each day: take the top-N scores -> next session, buy if price trades above the trigger
(skip if it gaps beyond the chase limit) -> half off at T1 with stop moved to entry,
rest at T2 / stop / time stop. If stop and target are hit on the same day the stop is
assumed first (conservative). Costs are deducted. News/events are not in the backtest
(no reliable history), so it tests the technical engine only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .scoring import trade_plan


def simulate_trade(df: pd.DataFrame, signal_idx: int, plan: dict, max_hold: int = config.MAX_HOLD_DAYS,
                   cost_pct: float = config.ROUND_TRIP_COST_PCT) -> dict | None:
    """Simulate from the bar after `signal_idx`. Returns None if not triggered within 1 session."""
    if signal_idx + 1 >= len(df):
        return {"status": "Pending (next session)"}
    trig, stop0, t1, t2 = plan["entry_trigger"], plan["stop"], plan["t1"], plan["t2"]
    risk = trig - stop0
    zone_hi = plan.get("zone_high") or trig + config.MAX_CHASE_ATR * (risk / config.ATR_STOP_MULT)
    d1 = df.iloc[signal_idx + 1]
    if d1["high"] < trig:
        return {"status": "Not triggered", "entry_date": df.index[signal_idx + 1]}
    if d1["open"] > zone_hi:
        return {"status": "Skipped (gap up beyond zone)", "entry_date": df.index[signal_idx + 1]}
    entry = max(d1["open"], trig)
    risk = entry - stop0
    if risk <= 0:
        return None
    stop, half_done, realized = stop0, False, 0.0
    status, exit_px, exit_date = "Open", np.nan, None
    last = min(len(df) - 1, signal_idx + max_hold)
    for j in range(signal_idx + 1, last + 1):
        bar = df.iloc[j]
        if bar["low"] <= stop:
            px = min(stop, bar["open"]) if j > signal_idx + 1 else stop
            r = (px - entry) / risk
            realized += (0.5 if half_done else 1.0) * r
            status = "T1 then stopped at entry" if half_done else "Stopped"
            exit_px, exit_date = px, df.index[j]
            break
        if not half_done and bar["high"] >= t1:
            realized += 0.5 * (t1 - entry) / risk
            half_done, stop = True, entry
        if half_done and bar["high"] >= t2:
            realized += 0.5 * (t2 - entry) / risk
            status, exit_px, exit_date = "T2 hit", t2, df.index[j]
            break
    else:
        if last - signal_idx >= max_hold:
            px = df.iloc[last]["close"]
            realized += (0.5 if half_done else 1.0) * (px - entry) / risk
            status, exit_px, exit_date = ("T1 + time exit" if half_done else "Time exit"), px, df.index[last]
        else:
            status = "T1 hit, running" if half_done else "Open"
            exit_px = df.iloc[-1]["close"]
            realized += (0.5 if half_done else 1.0) * (exit_px - entry) / risk
    cost_r = cost_pct * entry / risk
    return {"status": status, "entry_date": df.index[signal_idx + 1], "entry": round(entry, 2),
            "exit_date": exit_date, "exit": round(float(exit_px), 2) if exit_px == exit_px else np.nan,
            "r_multiple": round(realized - cost_r, 2), "risk_per_share": round(risk, 2)}


def run_backtest(feats: dict, total: pd.DataFrame, top_n: int = 10, min_score: float = config.DEFAULT_MIN_SCORE,
                 lookback_days: int = 250) -> tuple[pd.DataFrame, dict]:
    if total.empty:
        return pd.DataFrame(), {}
    dates = total.index[-lookback_days - 1:-1]
    busy_until: dict[str, pd.Timestamp] = {}
    trades = []
    for d in dates:
        row = total.loc[d].dropna().sort_values(ascending=False)
        row = row[row >= min_score]
        taken = 0
        for s, sc in row.items():
            if taken >= top_n:
                break
            f = feats[s]
            if d not in f.index:
                continue
            i = f.index.get_loc(d)
            fr = f.iloc[i]
            if pd.isna(fr["atr"]) or fr["atr_pct"] > config.MAX_ATR_PCT or fr["traded_value_cr"] < config.MIN_TRADED_VALUE_CR:
                continue
            taken += 1
            if s in busy_until and d <= busy_until[s]:
                continue
            res = simulate_trade(f, i, trade_plan(fr, 1e6, 1.0))
            if not res or "entry" not in res:
                continue
            busy_until[s] = res["exit_date"] or f.index[-1]
            trades.append({"signal_date": d.date(), "symbol": s, "score": round(sc, 1), **res})
    tr = pd.DataFrame(trades)
    if tr.empty:
        return tr, {"trades": 0}
    closed = tr[tr["exit_date"].notna()]
    r = closed["r_multiple"]
    eq = r.cumsum()
    stats = {
        "trades": int(len(closed)),
        "win_rate": float((r > 0).mean()) if len(r) else np.nan,
        "avg_r": float(r.mean()) if len(r) else np.nan,
        "expectancy_r": float(r.mean()) if len(r) else np.nan,
        "total_r": float(r.sum()),
        "max_drawdown_r": float((eq - eq.cummax()).min()) if len(eq) else np.nan,
        "profit_factor": float(r[r > 0].sum() / -r[r < 0].sum()) if (r < 0).any() else np.nan,
    }
    return tr, stats


def compare_smart(feats: dict, total: pd.DataFrame, smart_pts: pd.DataFrame, top_n: int = 10,
                  min_score: float = config.DEFAULT_MIN_SCORE, warmup: int = 23) -> dict | None:
    """Same backtest twice over the days where smart-money history exists: without and with smart points."""
    if smart_pts is None or smart_pts.empty or total.empty:
        return None
    common = total.index.intersection(smart_pts.index)
    if len(common) <= warmup + 10:
        return None
    usable = common[warmup:]
    lookback = int((total.index >= usable[0]).sum()) - 1
    if lookback < 10:
        return None
    add = smart_pts.reindex(index=total.index, columns=total.columns).fillna(0)
    total_s = (total + add).clip(lower=0, upper=100)
    _, base = run_backtest(feats, total, top_n, min_score, lookback)
    _, smart = run_backtest(feats, total_s, top_n, min_score, lookback)
    return {"base": base, "smart": smart, "days": lookback, "start": usable[0].date(), "end": total.index[-2].date()}
