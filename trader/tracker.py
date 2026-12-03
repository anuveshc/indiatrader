"""Track (a) the trades you actually take and (b) every day's recommended picks,
so you can see how the system is really performing over time.
Storage: Google Sheet (if configured) or CSV files - see storage.py."""
from __future__ import annotations

import pandas as pd

from . import config
from .backtest import simulate_trade
from .storage import StorageError, read_table, write_table

TRADE_COLS = ["id", "date", "symbol", "exchange", "qty", "entry", "stop", "t1", "t2",
              "status", "exit_price", "exit_date", "notes"]
PICK_COLS = ["as_of", "rank", "symbol", "exchange", "score", "setup", "entry_trigger", "stop", "t1", "t2"]
NUM_TRADE = ["id", "qty", "entry", "stop", "t1", "t2", "exit_price"]


# ------------------------------------------------------------ your trades
def load_trades() -> pd.DataFrame:
    df = read_table("Trades", TRADE_COLS, config.TRADES_FILE)
    for c in NUM_TRADE:
        df[c] = pd.to_numeric(df[c].replace("", None), errors="coerce")
    for c in [c for c in TRADE_COLS if c not in NUM_TRADE]:
        df[c] = df[c].fillna("").astype(str).replace({"nan": "", "None": ""})
    return df


def save_trades(df: pd.DataFrame):
    df = df.copy()
    df = df[df["symbol"].fillna("").astype(str).str.strip() != ""]
    if len(df) and df["id"].isna().any():
        start = int(pd.to_numeric(df["id"], errors="coerce").max() or 0)
        missing = df["id"].isna()
        df.loc[missing, "id"] = range(start + 1, start + 1 + missing.sum())
    if len(df):
        df["id"] = pd.to_numeric(df["id"], errors="coerce").astype("Int64")
        df["qty"] = pd.to_numeric(df["qty"], errors="coerce").astype("Int64")
    write_table("Trades", df, TRADE_COLS, config.TRADES_FILE)


def add_planned(picks: pd.DataFrame, exchange: str) -> int:
    df = load_trades()
    next_id = int(df["id"].max()) + 1 if len(df) and df["id"].notna().any() else 1
    new = []
    for _, r in picks.iterrows():
        new.append({"id": next_id, "date": str(pd.Timestamp.today().date()), "symbol": r["symbol"],
                    "exchange": exchange, "qty": int(r["qty"]), "entry": r["entry_trigger"], "stop": r["stop"],
                    "t1": r["t1"], "t2": r["t2"], "status": "Planned", "exit_price": None, "exit_date": "",
                    "notes": r.get("setup", "")})
        next_id += 1
    out = pd.concat([df, pd.DataFrame(new)], ignore_index=True) if len(df) else pd.DataFrame(new)
    save_trades(out)
    return len(new)


def live_status(trades: pd.DataFrame, last_price: dict[str, float]) -> pd.DataFrame:
    if trades.empty:
        return trades
    t = trades.copy()
    t["ltp"] = t["symbol"].map(last_price)
    for c in ["qty", "entry", "stop", "t1", "t2", "exit_price"]:
        t[c] = pd.to_numeric(t[c], errors="coerce")
    px = t["exit_price"].where(t["status"].isin(["Closed"]), t["ltp"])
    t["pnl_rs"] = ((px - t["entry"]) * t["qty"]).round(0)
    t["pnl_%"] = (100 * (px / t["entry"] - 1)).round(2)

    def signal(r):
        if r["status"] in ("Closed", "Cancelled") or pd.isna(r["ltp"]):
            return ""
        if r["ltp"] <= r["stop"]:
            return "STOP HIT - exit"
        if r["ltp"] >= r["t2"]:
            return "T2 reached - book profit"
        if r["ltp"] >= r["t1"]:
            return "T1 reached - book half, stop to entry"
        if r["status"] == "Planned" and r["ltp"] >= r["entry"]:
            return "Trigger crossed - entry valid"
        return "Hold" if r["status"] == "Open" else "Waiting for trigger"
    t["action"] = t.apply(signal, axis=1)
    return t


# ------------------------------------------------------------ picks history
def load_picks() -> pd.DataFrame:
    return read_table("Picks", PICK_COLS, config.PICKS_HISTORY_FILE)


def save_picks(picks: pd.DataFrame, exchange: str) -> bool:
    """Appends today's picks (replacing an earlier run from the same day). Returns False if storage
    couldn't be read - in that case nothing is written, so history is never wiped."""
    if picks.empty:
        return True
    try:
        old = load_picks()
    except StorageError:
        return False
    p = picks.copy()
    p["exchange"] = exchange
    p["as_of"] = p["as_of"].astype(str)
    p = p[PICK_COLS].astype(str)
    if len(old):
        old = old[~((old["as_of"].astype(str) == p["as_of"].iloc[0]) & (old["exchange"] == exchange))]
        p = pd.concat([old, p], ignore_index=True)
    write_table("Picks", p, PICK_COLS, config.PICKS_HISTORY_FILE)
    return True


def evaluate_picks(history: pd.DataFrame, daily: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """What happened to every past recommendation (using the same rules as the backtest)."""
    rows = []
    for _, p in history.iterrows():
        df = daily.get(p["symbol"])
        if df is None:
            continue
        try:
            d = pd.Timestamp(p["as_of"])
            plan = {k: float(p[k]) for k in ["entry_trigger", "stop", "t1", "t2"]}
        except (ValueError, TypeError):
            continue
        if d not in df.index:
            continue
        i = df.index.get_loc(d)
        res = simulate_trade(df, i, plan) or {}
        rows.append({**p.to_dict(), **res})
    return pd.DataFrame(rows)
