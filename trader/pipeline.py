"""One call that runs the whole daily analysis."""
from __future__ import annotations

import logging

import pandas as pd

from . import config
from .corporate import event_flags, upcoming_events, yahoo_events
from .data import fetch_daily, fetch_intraday, split_partial_session
from .news import aggregate_sentiment, fetch_news
from .scoring import build_panel, market_regime, pick_top, rank_today
from .sectors import analyse_sectors, fetch_sector_history, map_stock_to_sector, nse_snapshot
from . import smartmoney
from .storage import StorageError, read_table, write_table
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
        with_sectors: bool = True, with_smart: bool = True, include_smart: bool = True,
        engine: str = "Classic rules", progress=None) -> dict:
    def step(msg, frac):
        if progress:
            progress(msg, frac)

    step("Loading universe", 0.02)
    universe, usrc = load_universe(universe_choice, exchange, custom_text)
    syms = list(universe["symbol"])

    step(f"Downloading 2 years of daily prices for {len(syms)} stocks", 0.08)
    bench_sym = config.BENCHMARK[exchange]
    daily = split_partial_session(fetch_daily(syms + [bench_sym], exchange, period="2y"))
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

    smart = {"table": pd.DataFrame(), "points": pd.DataFrame(), "participant": pd.DataFrame(),
             "flows": pd.DataFrame(), "regime": {}, "status": {}}
    if with_smart:
        step("Reading institutional footprints (delivery, open interest)", 0.8)
        fields, oi = smartmoney.load_panels(syms, n_days=30)
        smart["points"], smart["table"] = smartmoney.compute_signals(fields, oi)
        step("Reading FII / DII positioning", 0.83)
        smart["participant"] = smartmoney.load_participant_history(60)
        smart["flows"] = update_flows(smartmoney.fetch_fii_dii_today())
        smart["regime"] = smartmoney.smart_regime(smart["participant"], smart["flows"])
        smart["status"] = smartmoney.status()
    smart_tbl = smart["table"] if not smart["table"].empty else None

    ai_live, base_override, ai_err = None, None, None
    if engine in ("AI model", "Blend"):
        step("Training the AI model on 5 years of history (first run of the day takes ~1 minute)", 0.835)
        try:
            from . import ml
            d5 = split_partial_session(fetch_daily(syms + [bench_sym], exchange, period="5y", ttl_min=60 * 6))
            b5 = d5.pop(bench_sym, None)
            ai_live = ml.train_live(d5, b5, universe)
            classic_last = total.iloc[-1]
            if engine == "AI model":
                base_override = ai_live["pred"]["ai_score"].to_dict()
            else:
                ai_raw = ai_live["pred"]["pred_r"].rank(pct=True) * 100
                base_override = {s_: 0.5 * float(classic_last.get(s_, 0)) + 0.5 * float(ai_raw.get(s_, 0))
                                 for s_ in classic_last.index}
        except Exception as e:     # never let the AI engine break the app
            log.exception("AI engine failed")
            ai_err = f"AI engine unavailable ({type(e).__name__}: {e}). Showing Classic rules instead."
            ai_live, base_override = None, None
    ai_pred = ai_live["pred"] if ai_live else None
    ranked = rank_today(feats, pts, total, universe, capital, risk_pct, sentiment, flags, smart_tbl, include_smart,
                        base_override, ai_pred)
    ranked["sector_index"] = [map_stock_to_sector(r.symbol, r.company, r.sector) for r in ranked.itertuples()]

    sectors = {"table": pd.DataFrame(), "rrg": {}, "returns": pd.DataFrame(), "used": {}, "hist": {}}
    if with_sectors:
        step("Analysing NSE sectoral indices", 0.84)
        shist, used = fetch_sector_history()
        nifty = bench if exchange == "NSE" else fetch_daily(["^NSEI"], "NSE", period="2y").get("^NSEI")
        nifty = split_partial_session({"n": nifty})["n"] if nifty is not None else None
        shist = split_partial_session(shist)
        sectors = analyse_sectors(shist, nifty, ranked, feats, None, nse_snapshot())
        sectors.update({"used": used, "hist": shist, "nifty": nifty})
        if not sectors["table"].empty:
            status = sectors["table"].set_index("sector")["rotation"]
            ranked["sector_trend"] = ranked["sector_index"].map(status).fillna("-")
    if "sector_trend" not in ranked:
        ranked["sector_trend"] = "-"

    picks = pick_top(ranked, top_n, min_score)
    if not sectors["table"].empty and "top_picks" in sectors["table"]:
        counts = picks["sector_index"].value_counts() if not picks.empty else pd.Series(dtype=int)
        sectors["table"]["top_picks"] = sectors["table"]["sector"].map(counts).fillna(0).astype(int)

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
            "events": events, "events_source": esrc, "news": news, "timing": timing, "exchange": exchange,
            "sectors": sectors, "smart": smart, "include_smart": include_smart,
            "engine": engine if (base_override is not None or engine == "Classic rules") else "Classic rules",
            "ai_live": ai_live, "ai_error": ai_err, "universe_df": universe,
            "daily5_key": (tuple(syms), exchange)}


FLOW_COLS = ["date", "fii_net", "dii_net"]


def update_flows(today: dict | None) -> pd.DataFrame:
    """Keeps a day-by-day history of FII/DII net cash flows in your storage (Google Sheet or CSV)."""
    path = config.DATA_DIR / "flows.csv"
    try:
        hist = read_table("Flows", FLOW_COLS, path)
    except StorageError:
        hist = pd.DataFrame(columns=FLOW_COLS)
    if today and pd.notna(today.get("date")):
        d = pd.Timestamp(today["date"]).strftime("%Y-%m-%d")
        hist = hist[hist["date"].astype(str) != d]
        hist = pd.concat([hist, pd.DataFrame([{"date": d, "fii_net": today.get("fii_net"),
                                                "dii_net": today.get("dii_net")}])], ignore_index=True)
        try:
            write_table("Flows", hist.sort_values("date"), FLOW_COLS, path)
        except StorageError:
            pass
    if hist.empty:
        return pd.DataFrame(columns=["fii_net", "dii_net"])
    out = hist.assign(date=pd.to_datetime(hist["date"], errors="coerce")).dropna(subset=["date"])
    out = out.set_index("date").sort_index()
    return out[["fii_net", "dii_net"]].apply(pd.to_numeric, errors="coerce").tail(60)
