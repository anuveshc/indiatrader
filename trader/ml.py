"""AI scoring engine.

Instead of hand-written rules, a gradient-boosted tree model learns from ~45 measurements per stock per day
which setups actually paid off under the app's own trade plan (buy above the trigger, ATR stop, T1/T2,
10-day time stop, costs). Target = realised R-multiple of that trade.

Honesty measures
  * Walk-forward: train on the past, predict the next quarter, retrain, repeat. Predictions used for
    evaluation are always out-of-sample.
  * Purged gap: a training row's outcome uses the next ~11 sessions, so training data stops 11 sessions
    before each test block (otherwise future prices leak into training).
  * Head-to-head: the classic rule engine is evaluated on exactly the same days with the same simulator.
"""
from __future__ import annotations

import hashlib
import logging
import time

import numpy as np
import pandas as pd

from . import config
from .data import _cache_get, _cache_put
from .indicators import add_all, rsi

log = logging.getLogger(__name__)

HORIZON = config.MAX_HOLD_DAYS + 1     # bars a label looks ahead (entry day + hold)
R_CLIP = (-1.5, 3.0)

FEATURE_LABELS = {
    "r1": "1-day return", "r5": "1-week return", "r10": "2-week return", "r21": "1-month return",
    "r63": "3-month return", "r126": "6-month return", "r252": "1-year return",
    "dist_52wh": "distance from 52-week high", "dist_52wl": "distance from 52-week low",
    "ext_atr": "stretch above 20-EMA (ATRs)", "d_ema50": "distance from 50-EMA", "d_ema200": "distance from 200-EMA",
    "ema20_slope": "20-EMA slope", "rsi14": "RSI(14)", "rsi2": "RSI(2) short-term pullback",
    "macd_n": "MACD histogram", "adx": "trend strength (ADX)", "di_spread": "+DI minus -DI",
    "bb_pctb": "position in Bollinger band", "bb_width": "Bollinger band width", "atr_pct": "daily volatility (ATR %)",
    "rv20": "20-day realised volatility", "rv_ratio": "volatility expansion", "vol_ratio": "5d vs 50d volume",
    "vol_z": "today's volume vs normal", "gap": "opening gap", "clv": "close location in day's range",
    "clv5": "close location (5-day avg)", "up10": "up-days in last 10", "rs20": "1-month strength vs index",
    "rs60": "3-month strength vs index", "sector_rel63": "3-month return vs sector peers",
    "tv_rank": "liquidity rank", "idx_r21": "index 1-month return", "idx_above200": "index above 200-DMA",
    "idx_rv20": "index volatility", "idx_d_ema50": "index distance from 50-DMA", "breadth50": "market breadth",
}
RANKED = ["r5", "r21", "r63", "r126", "r252", "rs20", "rs60", "vol_ratio", "atr_pct", "dist_52wh", "rsi2",
          "ext_atr", "sector_rel63"]


# ------------------------------------------------------------------ features
def stock_features(df: pd.DataFrame, bench_close: pd.Series | None) -> pd.DataFrame:
    f = add_all(df, bench_close)
    c, o, h, l, v = f["close"], f["open"], f["high"], f["low"], f["volume"]
    ret = c.pct_change()
    x = pd.DataFrame(index=f.index)
    for n in (1, 5, 10, 21, 63, 126, 252):
        x[f"r{n}"] = c.pct_change(n)
    x["dist_52wh"] = c / h.rolling(252, min_periods=120).max() - 1
    x["dist_52wl"] = c / l.rolling(252, min_periods=120).min() - 1
    x["ext_atr"] = f["ext_atr"]
    x["d_ema50"] = c / f["ema50"] - 1
    x["d_ema200"] = c / f["ema200"] - 1
    x["ema20_slope"] = f["ema20_slope"]
    x["rsi14"] = f["rsi"]
    x["rsi2"] = rsi(c, 2)
    x["macd_n"] = f["macd_hist"] / c
    x["adx"] = f["adx"]
    x["di_spread"] = f["pdi"] - f["mdi"]
    x["bb_pctb"] = (c - f["bb_lo"]) / (f["bb_up"] - f["bb_lo"])
    x["bb_width"] = (f["bb_up"] - f["bb_lo"]) / f["bb_mid"]
    x["atr_pct"] = f["atr_pct"]
    x["rv20"] = ret.rolling(20).std()
    x["rv_ratio"] = x["rv20"] / ret.rolling(100, min_periods=60).std()
    x["vol_ratio"] = f["vol_ratio"]
    x["vol_z"] = v / v.rolling(50).mean()
    x["gap"] = o / c.shift(1) - 1
    rng = (h - l).replace(0, np.nan)
    x["clv"] = (c - l) / rng
    x["clv5"] = x["clv"].rolling(5).mean()
    x["up10"] = (ret > 0).rolling(10).mean()
    x["rs20"], x["rs60"] = f["rs20"], f["rs60"]
    x["traded_value_cr"] = f["traded_value_cr"]
    return x.replace([np.inf, -np.inf], np.nan), f


def fast_labels(f: pd.DataFrame, cost: float = config.ROUND_TRIP_COST_PCT) -> np.ndarray:
    """Realised R of the app's swing plan for every day (NaN if not triggered / not yet resolved).
    Mirrors scoring.trade_plan + backtest.simulate_trade, on numpy arrays for speed."""
    o, h, l, c = (f[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    atr, low5 = f["atr"].to_numpy(float), f["low5"].to_numpy(float)
    n, hold = len(c), config.MAX_HOLD_DAYS
    out = np.full(n, np.nan)
    for i in range(n - 1):
        a = atr[i]
        if not a > 0:
            continue
        trig = h[i] * (1 + config.ENTRY_BUFFER_PCT)
        zone = trig + config.MAX_CHASE_ATR * a
        stop = trig - config.ATR_STOP_MULT * a
        sl = low5[i] - 0.1 * a
        if stop < sl <= trig - 0.8 * a:
            stop = sl
        j = i + 1
        if h[j] < trig or o[j] > zone:
            continue
        entry = max(o[j], trig)
        risk = entry - stop
        if risk <= 0:
            continue
        rp = trig - stop
        t1, t2 = trig + config.T1_R * rp, trig + config.T2_R * rp
        half, real, s, done = False, 0.0, stop, False
        last = min(n - 1, i + hold)
        for k in range(j, last + 1):
            if l[k] <= s:
                px = min(s, o[k]) if k > j else s
                real += (0.5 if half else 1.0) * (px - entry) / risk
                done = True
                break
            if not half and h[k] >= t1:
                real += 0.5 * (t1 - entry) / risk
                half, s = True, entry
            if half and h[k] >= t2:
                real += 0.5 * (t2 - entry) / risk
                done = True
                break
        if not done:
            if last - i >= hold:
                real += (0.5 if half else 1.0) * (c[last] - entry) / risk
            else:
                continue          # future not known yet
        out[i] = real - cost * entry / risk
    return out


def build_dataset(daily: dict[str, pd.DataFrame], bench: pd.DataFrame | None,
                  universe: pd.DataFrame | None = None, progress=None):
    """Returns (X long DataFrame indexed by [date, symbol] incl. 'label', feats dict for the simulator)."""
    bclose = bench["close"] if bench is not None and not bench.empty else None
    frames, feats = [], {}
    syms = [s for s, d in daily.items() if d is not None and len(d) > 300]
    for k, s in enumerate(syms):
        x, f = stock_features(daily[s], bclose)
        x["label"] = fast_labels(f)
        x["symbol"] = s
        frames.append(x)
        feats[s] = f
        if progress:
            progress(0.5 * (k + 1) / len(syms))
    X = pd.concat(frames).reset_index().rename(columns={"index": "date", "Date": "date"})
    X = X.rename(columns={X.columns[0]: "date"}) if "date" not in X.columns else X

    # sector-relative momentum (NSE industry from the universe list)
    if universe is not None and "sector" in universe:
        sec = universe.set_index("symbol")["sector"]
        X["sector"] = X["symbol"].map(sec).fillna("-")
        X["sector_rel63"] = X["r63"] - X.groupby(["date", "sector"])["r63"].transform("median")
        X = X.drop(columns="sector")
    else:
        X["sector_rel63"] = np.nan
    X["tv_rank"] = X.groupby("date")["traded_value_cr"].rank(pct=True)
    for col in RANKED:
        X[f"{col}_rk"] = X.groupby("date")[col].rank(pct=True)

    # market regime
    if bclose is not None:
        b = bclose
        ema50 = b.ewm(span=50, adjust=False).mean()
        ema200 = b.ewm(span=200, adjust=False).mean()
        mkt = pd.DataFrame({"idx_r21": b.pct_change(21), "idx_above200": (b > ema200).astype(float),
                            "idx_rv20": b.pct_change().rolling(20).std(), "idx_d_ema50": b / ema50 - 1})
        X = X.merge(mkt, left_on="date", right_index=True, how="left")
    above = pd.concat({s: (f["close"] > f["ema50"]).astype(float) for s, f in feats.items()}, axis=1)
    X["breadth50"] = X["date"].map(above.mean(axis=1))
    X = X.set_index(["date", "symbol"]).sort_index()
    return X, feats


def feature_columns(X: pd.DataFrame) -> list[str]:
    return [c for c in X.columns if c not in ("label", "traded_value_cr")]


def _eligible(X: pd.DataFrame) -> pd.Series:
    return (X["traded_value_cr"] >= config.MIN_TRADED_VALUE_CR) & (X["atr_pct"] <= config.MAX_ATR_PCT) \
        & X["atr_pct"].notna() & X["r252"].notna()


# ------------------------------------------------------------------ models
def _models():
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    common = dict(max_iter=250, learning_rate=0.04, max_leaf_nodes=24, min_samples_leaf=300,
                  l2_regularization=2.0, random_state=7)
    return HistGradientBoostingRegressor(**common), HistGradientBoostingClassifier(**common)


def fit(X: pd.DataFrame, cols: list[str]):
    tr = X[_eligible(X) & X["label"].notna()]
    y = tr["label"].clip(*R_CLIP)
    reg, clf = _models()
    reg.fit(tr[cols], y)
    clf.fit(tr[cols], (y > 0).astype(int))
    return reg, clf, len(tr)


def walk_forward(X: pd.DataFrame, min_train_days: int = 500, block: int = 63, progress=None) -> dict:
    """Out-of-sample predictions for every eligible stock-day after the first `min_train_days`."""
    cols = feature_columns(X)
    dates = X.index.get_level_values(0).unique().sort_values()
    first_valid = X[X["r252"].notna()].index.get_level_values(0).min()
    dates = dates[dates >= first_valid]
    if len(dates) < min_train_days + block:
        min_train_days = max(150, len(dates) - 2 * block)
    starts = list(range(min_train_days, len(dates), block))
    preds, n_train = [], []
    for k, si in enumerate(starts):
        train_end = dates[si - HORIZON]
        test = dates[si: si + block]
        Xtr = X[X.index.get_level_values(0) <= train_end]
        reg, clf, n = fit(Xtr, cols)
        Xte = X[X.index.get_level_values(0).isin(test) & _eligible(X)]
        if len(Xte):
            p = pd.DataFrame({"pred_r": reg.predict(Xte[cols]), "p_win": clf.predict_proba(Xte[cols])[:, 1],
                              "label": Xte["label"]}, index=Xte.index)
            preds.append(p)
        n_train.append(n)
        if progress:
            progress(0.5 + 0.45 * (k + 1) / len(starts))
    P = pd.concat(preds) if preds else pd.DataFrame(columns=["pred_r", "p_win", "label"])
    return {"preds": P, "oos_start": dates[min_train_days], "oos_end": dates[-1], "retrains": len(starts),
            "train_rows_last": n_train[-1] if n_train else 0, "cols": cols, "last_model": (reg, clf) if starts else None}


def ai_score_frame(P: pd.DataFrame, min_pred: float = 0.0) -> pd.DataFrame:
    """0-100 daily rank of predicted R (0 where the model expects a loss) as [dates x symbols]."""
    rk = P.groupby(level=0)["pred_r"].rank(pct=True) * 100
    rk = rk.where(P["pred_r"] > min_pred, 0)
    return rk.unstack()


def diagnostics(P: pd.DataFrame) -> dict:
    lab = P.dropna(subset=["label"])
    if lab.empty:
        return {}
    ic = lab.groupby(level=0).apply(lambda d: d["pred_r"].corr(d["label"], method="spearman") if len(d) > 10 else np.nan)
    lab = lab.assign(decile=pd.qcut(lab["pred_r"].rank(method="first"), 10, labels=range(1, 11)))
    dec = lab.groupby("decile", observed=True)["label"].agg(["mean", "count"])
    dec["win_rate"] = lab.groupby("decile", observed=True)["label"].apply(lambda s: (s > 0).mean())
    return {"ic_mean": float(ic.mean()), "ic_hit": float((ic > 0).mean()), "ic_series": ic.dropna(),
            "deciles": dec, "n": len(lab)}


def importance(model, X: pd.DataFrame, cols: list[str], n: int = 6000, seed: int = 1) -> pd.Series:
    """Permutation importance: how much the rank-correlation of predictions with outcomes drops
    when one feature is shuffled."""
    data = X[_eligible(X) & X["label"].notna()].tail(n)
    if len(data) < 500:
        return pd.Series(dtype=float)
    rng = np.random.default_rng(seed)
    y = data["label"].clip(*R_CLIP)
    base = pd.Series(model.predict(data[cols])).corr(y.reset_index(drop=True), method="spearman")
    out = {}
    for c in cols:
        d = data[cols].copy()
        d[c] = rng.permutation(d[c].to_numpy())
        out[c] = base - pd.Series(model.predict(d)).corr(y.reset_index(drop=True), method="spearman")
    return pd.Series(out).sort_values(ascending=False)


def drivers(row: pd.Series, imp: pd.Series, top: int = 8) -> list[str]:
    """Plain-English reasons: the stock's standing on the model's most important features."""
    out, seen = [], set()
    for c in imp.index[:top]:
        base = c[:-3] if c.endswith("_rk") else c
        if base in seen:
            continue
        seen.add(base)
        rk = row.get(f"{base}_rk")
        if rk is None or pd.isna(rk):
            continue
        name = FEATURE_LABELS.get(base, base)
        if rk >= 0.8:
            out.append(f"{name}: top {max(1, round(100 * (1 - rk)))}%")
        elif rk <= 0.2:
            out.append(f"{name}: bottom {max(1, round(100 * rk))}%")
        if len(out) == 3:
            break
    return out


# ------------------------------------------------------------------ live scoring (cached)
def _key(daily: dict, tag: str) -> str:
    last = max(d.index[-1] for d in daily.values() if len(d))
    h = hashlib.md5(",".join(sorted(daily)).encode()).hexdigest()[:10]
    return f"ml|{tag}|{h}|{pd.Timestamp(last):%Y%m%d}"


def train_live(daily, bench, universe, progress=None) -> dict:
    """Final model on all data (purged), predictions for the latest day. Cached per universe and day."""
    key = _key(daily, "live")
    hit = _cache_get(key, 60 * 12)
    if hit is not None:
        return hit
    t0 = time.time()
    X, _ = build_dataset(daily, bench, universe, progress)
    cols = feature_columns(X)
    dates = X.index.get_level_values(0).unique().sort_values()
    train_end = dates[-HORIZON - 1]
    reg, clf, n = fit(X[X.index.get_level_values(0) <= train_end], cols)
    if progress:
        progress(0.85)
    today = X.xs(dates[-1], level=0)
    elig = _eligible(today.assign(r252=today["r252"]))
    td = today[elig]
    pred = pd.DataFrame({"pred_r": reg.predict(td[cols]), "p_win": clf.predict_proba(td[cols])[:, 1]}, index=td.index)
    pred["ai_score"] = (pred["pred_r"].rank(pct=True) * 100).where(pred["pred_r"] > 0, 0).round(1)
    imp = importance(reg, X[X.index.get_level_values(0) <= train_end], cols, n=4000)
    pred["ai_drivers"] = [drivers(td.loc[s], imp) for s in pred.index]
    out = {"pred": pred, "importance": imp, "train_rows": n, "train_end": train_end, "as_of": dates[-1],
           "secs": round(time.time() - t0, 1)}
    _cache_put(key, out)
    if progress:
        progress(1.0)
    return out


def validate(daily, bench, universe, top_n: int, min_score: float, progress=None) -> dict:
    """Walk-forward AI vs Classic vs Blend over the same out-of-sample days. Cached per universe and day."""
    key = _key(daily, f"val{top_n}_{min_score}")
    hit = _cache_get(key, 60 * 12)
    if hit is not None:
        return hit
    from .backtest import run_backtest
    from .scoring import build_panel
    X, feats = build_dataset(daily, bench, universe, progress)
    wf = walk_forward(X, progress=progress)
    P = wf["preds"]
    if P.empty:
        return {"error": "Not enough history to validate."}
    feats_c, _, classic = build_panel(daily, bench)
    ai = ai_score_frame(P).reindex(index=classic.index, columns=classic.columns).fillna(0)
    ai_raw = (P.groupby(level=0)["pred_r"].rank(pct=True) * 100).unstack() \
        .reindex(index=classic.index, columns=classic.columns)
    blend = (0.5 * classic + 0.5 * ai_raw).where(ai_raw.notna(), 0)
    lookback = int((classic.index >= wf["oos_start"]).sum()) - 1
    results, trades = {}, {}
    for name, frame, ms in [("Classic rules", classic, min_score), ("AI model", ai, 50), ("Blend", blend, min_score)]:
        tr, st = run_backtest(feats_c, frame, top_n, ms, lookback)
        results[name], trades[name] = st, tr
    imp = importance(wf["last_model"][0], X, wf["cols"]) if wf["last_model"] else pd.Series(dtype=float)
    out = {"results": results, "trades": trades, "diag": diagnostics(P), "importance": imp,
           "oos_start": wf["oos_start"], "oos_end": wf["oos_end"], "retrains": wf["retrains"],
           "train_rows_last": wf["train_rows_last"], "lookback": lookback}
    _cache_put(key, out)
    if progress:
        progress(1.0)
    return out
