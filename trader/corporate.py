"""Corporate actions (dividends, splits, bonus, rights, buybacks) and board meetings
(results, fund raising) from the NSE website, with a Yahoo Finance fallback.

NSE's site needs browser-like headers and a cookie from the home page. It sometimes
blocks non-Indian IPs or rate-limits; the app keeps working without it.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import pandas as pd
import requests

from .data import demo_mode, yahoo_ticker

log = logging.getLogger(__name__)

NSE_HOME = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
}


def _nse_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(NSE_HEADERS)
    s.get(NSE_HOME, timeout=10)
    return s


def _nse_get(session: requests.Session, path: str, params: dict):
    r = session.get(NSE_HOME + path, params=params, timeout=15)
    r.raise_for_status()
    return r.json()


def upcoming_events(symbols: list[str], days_ahead: int = 30, days_back: int = 7) -> tuple[pd.DataFrame, str]:
    """Market-wide calendar filtered to `symbols`.
    Returns (DataFrame[symbol, date, type, details], source)."""
    if demo_mode():
        today = pd.Timestamp.today().normalize()
        rows = []
        for i, s in enumerate(symbols[:12]):
            kind = ["Board meeting", "Corporate action"][i % 2]
            det = ["Financial results", "Dividend - Rs 5 per share", "Bonus 1:1", "Fund raising"][i % 4]
            rows.append({"symbol": s, "date": today + pd.Timedelta(days=i % 9), "type": kind, "details": det})
        return pd.DataFrame(rows), "Demo data"

    syms = set(symbols)
    start = (date.today() - timedelta(days=days_back)).strftime("%d-%m-%Y")
    end = (date.today() + timedelta(days=days_ahead)).strftime("%d-%m-%Y")
    rows = []
    try:
        s = _nse_session()
        acts = _nse_get(s, "/api/corporates-corporateActions",
                        {"index": "equities", "from_date": start, "to_date": end})
        for a in acts or []:
            if a.get("symbol") in syms:
                rows.append({"symbol": a.get("symbol"), "date": pd.to_datetime(a.get("exDate"), dayfirst=True,
                                                                                errors="coerce"),
                             "type": "Corporate action (ex-date)", "details": a.get("subject", "")})
        bms = _nse_get(s, "/api/corporate-board-meetings",
                       {"index": "equities", "from_date": start, "to_date": end})
        for b in bms or []:
            if b.get("bm_symbol") in syms:
                rows.append({"symbol": b.get("bm_symbol"),
                             "date": pd.to_datetime(b.get("bm_date"), dayfirst=True, errors="coerce"),
                             "type": "Board meeting", "details": b.get("bm_purpose") or b.get("bm_desc", "")})
        df = pd.DataFrame(rows, columns=["symbol", "date", "type", "details"])
        return df.sort_values("date"), "NSE corporate filings"
    except Exception as e:
        log.warning("NSE calendar unavailable: %s", e)
        return pd.DataFrame(columns=["symbol", "date", "type", "details"]), f"NSE unavailable ({type(e).__name__})"


def yahoo_events(symbol: str, exchange: str = "NSE") -> pd.DataFrame:
    """Fallback per stock: next earnings / ex-dividend date + recent dividends & splits."""
    if demo_mode():
        return pd.DataFrame()
    import yfinance as yf
    rows = []
    try:
        t = yf.Ticker(yahoo_ticker(symbol, exchange))
        cal = t.calendar or {}
        if isinstance(cal, dict):
            for k in ("Earnings Date", "Ex-Dividend Date", "Dividend Date"):
                v = cal.get(k)
                vals = v if isinstance(v, (list, tuple)) else [v]
                for d in vals:
                    if d is not None:
                        rows.append({"symbol": symbol, "date": pd.Timestamp(d), "type": k, "details": "Yahoo calendar"})
        acts = t.actions
        if acts is not None and not acts.empty:
            for d, r in acts.tail(6).iterrows():
                if r.get("Dividends", 0):
                    rows.append({"symbol": symbol, "date": pd.Timestamp(d).tz_localize(None), "type": "Dividend (past)",
                                 "details": f"Rs {r['Dividends']:.2f}"})
                if r.get("Stock Splits", 0):
                    rows.append({"symbol": symbol, "date": pd.Timestamp(d).tz_localize(None), "type": "Split (past)",
                                 "details": f"ratio {r['Stock Splits']}"})
    except Exception as e:
        log.warning("Yahoo events failed %s: %s", symbol, e)
    return pd.DataFrame(rows, columns=["symbol", "date", "type", "details"])


def event_flags(symbol: str, events: pd.DataFrame, within_days: int = 3) -> list[str]:
    """Human-readable warnings for events in the next few days."""
    if events is None or events.empty:
        return []
    today = pd.Timestamp.today().normalize()
    e = events[(events["symbol"] == symbol) & (events["date"] >= today)
               & (events["date"] <= today + pd.Timedelta(days=within_days + 2))]
    flags = []
    for _, r in e.iterrows():
        d = r["date"].strftime("%d %b")
        det = str(r["details"])
        if "result" in det.lower() or "earnings" in str(r["type"]).lower():
            flags.append(f"Results {d} - gap risk")
        elif "dividend" in det.lower():
            flags.append(f"Ex-dividend {d}")
        elif any(k in det.lower() for k in ("bonus", "split", "rights", "buyback")):
            flags.append(f"{det[:40]} ({d})")
        else:
            flags.append(f"{r['type']}: {det[:40]} ({d})")
    return flags
