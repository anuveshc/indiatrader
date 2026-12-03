"""When to enter and exit - learned from each stock's own intraday history.

For the last ~60 sessions of 15-minute bars we record:
  * the 15-min slot in which the day's LOW was made  -> historically best time to buy
  * the 15-min slot in which the day's HIGH was made -> historically best time to sell
  * average range per slot (volatility profile)
  * Opening-Range-Breakout (ORB) success: on days price broke the first-30-min high,
    how often did it close above that level?
Combined with NSE session rules (avoid the first 15 minutes, square off intraday
positions before the broker's auto square-off).
"""
from __future__ import annotations

import pandas as pd

from . import config

SLOT_LABELS = None


def _slot(ts: pd.Timestamp) -> str:
    return ts.strftime("%H:%M")


def _window(slots: list[str], slot_minutes: int = 15) -> str:
    start = pd.Timestamp(f"2000-01-01 {slots[0]}")
    end = pd.Timestamp(f"2000-01-01 {slots[-1]}") + pd.Timedelta(minutes=slot_minutes)
    return f"{start:%H:%M}-{end:%H:%M}"


def _best_window(dist: pd.Series, width: int = 3) -> tuple[str, float]:
    """Contiguous `width`-slot window with the highest share of occurrences."""
    if dist.empty:
        return "-", 0.0
    dist = dist.sort_index()
    best, best_share = None, -1.0
    idx = list(dist.index)
    for i in range(0, max(1, len(idx) - width + 1)):
        share = float(dist.iloc[i:i + width].sum())
        if share > best_share:
            best, best_share = idx[i:i + width], share
    return _window(best), best_share


def analyse(intra: pd.DataFrame) -> dict:
    if intra is None or intra.empty or len(intra) < 50:
        return {"available": False}
    df = intra.copy()
    df["date"] = df.index.date
    df["slot"] = [_slot(t) for t in df.index]
    days = df.groupby("date")
    low_slots, high_slots, orb_hits, orb_breaks = [], [], 0, 0
    for _, d in days:
        if len(d) < 10:
            continue
        low_slots.append(d["low"].idxmin())
        high_slots.append(d["high"].idxmax())
        orh = d.iloc[:2]["high"].max()     # first 30 minutes (two 15-min bars)
        rest = d.iloc[2:]
        if (rest["high"] > orh).any():
            orb_breaks += 1
            if d["close"].iloc[-1] > orh:
                orb_hits += 1
    n = len(low_slots)
    if n < 5:
        return {"available": False}
    low_dist = pd.Series([_slot(t) for t in low_slots]).value_counts(normalize=True)
    high_dist = pd.Series([_slot(t) for t in high_slots]).value_counts(normalize=True)
    # Ignore the very first bar for "entry" suggestions: lows there are often unfillable gaps
    low_ex_open = low_dist.drop(labels=[config.MARKET_OPEN], errors="ignore")
    low_ex_open = low_ex_open / low_ex_open.sum() if low_ex_open.sum() else low_ex_open
    entry_win, entry_share = _best_window(low_ex_open)
    exit_win, exit_share = _best_window(high_dist)
    rng = ((df["high"] - df["low"]) / df["close"]).groupby(df["slot"]).mean() * 100
    return {
        "available": True,
        "sessions": n,
        "low_dist": low_dist.sort_index(),
        "high_dist": high_dist.sort_index(),
        "range_by_slot": rng.sort_index(),
        "entry_window": entry_win,
        "entry_share": entry_share,
        "exit_window": exit_win,
        "exit_share": exit_share,
        "open_low_share": float(low_dist.get(config.MARKET_OPEN, 0)),
        "orb_break_days": orb_breaks,
        "orb_success": orb_hits / orb_breaks if orb_breaks else float("nan"),
    }


def timing_advice(t: dict, setup: str) -> dict:
    """Plain-English entry/exit guidance for a long trade."""
    general_entry = ("Skip 09:15-09:30 (opening auction volatility). Enter when price trades above the "
                     "entry trigger with volume, ideally 09:45-11:00 IST, or in the last 30 min (15:00-15:25) "
                     "if it is holding above the trigger into the close.")
    general_exit = (f"Swing: sell half at T1 and move the stop to entry; trail the rest under the 20-EMA or exit at T2. "
                    f"Time stop after {config.MAX_HOLD_DAYS} sessions. Intraday: always flat by {config.INTRADAY_SQUARE_OFF} IST.")
    if not t.get("available"):
        return {"entry_window": "09:45-11:00", "exit_window": "14:30-15:15",
                "entry_note": general_entry, "exit_note": general_exit, "orb": "-"}
    orb = t["orb_success"]
    orb_txt = (f"Opening-range breakout held into the close on {orb:.0%} of {t['orb_break_days']} breakout days"
               if t["orb_break_days"] else "-")
    entry_note = (f"Over the last {t['sessions']} sessions, the day's low (ex-first bar) fell in "
                  f"{t['entry_window']} IST {t['entry_share']:.0%} of the time. ")
    if t["open_low_share"] > 0.3:
        entry_note += f"The low was set in the first 15 min on {t['open_low_share']:.0%} of days - avoid chasing the open. "
    if setup == "Breakout" and orb == orb and orb >= 0.55:
        entry_note += "ORB has worked well here: buy a break of the first-30-min high."
    elif setup.startswith("Pullback"):
        entry_note += "For a pullback setup, look to buy near VWAP in that window."
    exit_note = (f"The day's high fell in {t['exit_window']} IST on {t['exit_share']:.0%} of sessions - "
                 f"a good window to book intraday profits or partial swing profits. " + general_exit)
    return {"entry_window": t["entry_window"], "exit_window": t["exit_window"],
            "entry_note": entry_note, "exit_note": exit_note, "orb": orb_txt}
