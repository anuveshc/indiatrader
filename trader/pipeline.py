"""One call that runs the whole daily analysis."""
from __future__ import annotations

import logging

import pandas as pd

from . import config
from .corporate import event_flags, upcoming_events, yahoo_events
from .data import fetch_daily, fetch_intraday
from .news import aggregate_sentiment, fetch_news
from .scoring import build_panel, market_regime, pick_top, rank_today
from .timing import analyse, timing_advice
from .universe import get_universe, parse_custom

log = logging.getLogger(__name__)


def load_universe(choice: str, exchange: str, custom_text: str = "") -> tuple[pd.DataFrame, str]:
    if choice == "Custom list" and custom_text.strip():
        return parse_custom(custom_text), "Custom list"
    if choice == "Most liquid 100 (from NIFTY 500)":
        u, src = get_universe("NIFTY 500")
        daily = fetch_daily(list(u["symbol"]), exchange, period="3mo")
        tv = {s: (d["close"] * d["volume"]).tail(20).mean() for s, d in daily.items()}
        u = u[u["symbol"].isin(tv)].assign(tv=lambda x: x["symbol"].map(tv))
        u = u.sort_values("tv", ascending=False).head(100).drop(columns="tv")
        return u.reset_index(drop=True), f"Top 100 by 20-day traded value from {src}"
    return get_universe("NIFTY 100")


def run(exchange: str = "NSE", universe_choice: str = "NIFTY 100", custom_text: str = "",
        capital: float = 500000, risk_pct: float = 1.0, min_score: float = config.DEFAULT_MIN_SCORE,
        top_n: int = 10, with_news: bool = True, with_events: bool = True, with_timing: bool = True,
        progress=None) -> dict:
    def step(msg, frac):
        if progress:
            progress(msg, frac)

    step("Loading universe", 0.02)
    universe, usrc = load_universe(universe_choice, exchange, custom_text)
    syms = list(universe["symbol"])

    step(f"Downloading 2 years of daily prices for {len(syms)} stocks", 0.08)
    bench_sym = config.BENCHMARK[exchange]
    daily = fetch_daily(syms + [bench_sym], exchange, period="2y")
    bench = daily.pop(bench_sym, None)

    step("Computing indicators and scores", 0.45)
    feats, pts, total = build_panel(daily, bench)
    regime = market_regime(bench, feats)
    ranked = rank_today(feats, pts, total, universe, capital, risk_pct)
    if ranked.empty:
        return {"error": "No price data returned. Check your internet connection or try again later.",
                "universe_source": usrc}

    events, esrc = pd.DataFrame(columns=["symbol", "date", "type", "details"]), "skipped"
    if with_events:
        step("Fetching corporate actions & board meetings", 0.55)
        events, esrc = upcoming_events(syms)
        if events.empty:  # fallback: Yahoo calendar for the leading candidates
            cand = list(ranked["symbol"].head(top_n * 2))
            yev = [yahoo_events(s, exchange) for s in cand]
            yev = [e for e in yev if not e.empty]
            if yev:
                events = pd.concat(yev, ignore_index=True)
                esrc += " -> Yahoo calendar fallback (top candidates)"

    sentiment, news = {}, {}
    if with_news:
        cand = ranked.head(top_n * 2)
        for k, (_, r) in enumerate(cand.iterrows()):
            step(f"Reading news: {r['symbol']}", 0.6 + 0.25 * k / len(cand))
            n = fetch_news(r["company"], r["symbol"])
            news[r["symbol"]] = n
            sentiment[r["symbol"]] = aggregate_sentiment(n)

    flags = {s: event_flags(s, events) for s in syms}
    ranked = rank_today(feats, pts, total, universe, capital, risk_pct, sentiment, flags)
    picks = pick_top(ranked, top_n, min_score)

    timing = {}
    if with_timing and not picks.empty:
        for k, (_, r) in enumerate(picks.iterrows()):
            step(f"Analysing intraday timing: {r['symbol']}", 0.86 + 0.13 * k / len(picks))
            t = analyse(fetch_intraday(r["symbol"], exchange))
            timing[r["symbol"]] = t
        adv = {s: timing_advice(timing[s], picks.set_index("symbol").loc[s, "setup"]) for s in timing}
        picks["entry_window"] = picks["symbol"].map(lambda s: adv.get(s, {}).get("entry_window", "-"))
        picks["exit_window"] = picks["symbol"].map(lambda s: adv.get(s, {}).get("exit_window", "-"))
        picks["entry_note"] = picks["symbol"].map(lambda s: adv.get(s, {}).get("entry_note", ""))
        picks["exit_note"] = picks["symbol"].map(lambda s: adv.get(s, {}).get("exit_note", ""))
        picks["orb"] = picks["symbol"].map(lambda s: adv.get(s, {}).get("orb", "-"))

    step("Done", 1.0)
    return {"universe": universe, "universe_source": usrc, "daily": daily, "bench": bench, "feats": feats,
            "pts": pts, "total": total, "ranked": ranked, "picks": picks, "regime": regime,
            "events": events, "events_source": esrc, "news": news, "timing": timing, "exchange": exchange}
