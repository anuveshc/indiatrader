"""India Trader - NSE/BSE Top-100 screener, charts, news, corporate actions and daily top-10 trade plans.

Run:  streamlit run app.py
Demo without internet:  TRADER_DEMO=1 streamlit run app.py
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from trader import backtest, config, ml, storage, tracker
from trader.storage import StorageError
from trader.data import (demo_mode, fetch_daily, fetch_intraday, fetch_quotes, market_is_open, nse_quote_url,
                         split_partial_session)
from trader.indicators import vwap_intraday
from trader.news import fetch_news, market_news
from trader.pipeline import run
from trader.timing import analyse, timing_advice

st.set_page_config(page_title="India Trader - Top 10 Daily", page_icon="📈", layout="wide")

UP, DOWN, ACCENT = "#16a34a", "#dc2626", "#2563eb"

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title("📈 India Trader")
    if demo_mode():
        st.warning("DEMO MODE - synthetic prices, not real market data.")
    exchange = st.radio("Exchange", ["NSE", "BSE"], horizontal=True)
    universe_choice = st.selectbox("Universe (top 100)", ["NIFTY 100", "Most liquid 100 (from NIFTY 500)", "Custom list"])
    custom = st.text_area("Symbols (comma separated)", "RELIANCE, TCS, HDFCBANK, INFY") \
        if universe_choice == "Custom list" else ""
    st.divider()
    capital = st.number_input("Trading capital (₹)", 10000, 100_000_000, 500_000, step=50_000)
    risk_pct = st.slider("Risk per trade (% of capital)", 0.25, 3.0, 1.0, 0.25,
                         help="Position size is set so that hitting the stop loses this much.")
    engine = st.selectbox("Scoring engine", ["Classic rules", "AI model", "Blend"],
                          help="Classic: hand-written trend/momentum rules. AI: gradient-boosted model trained on 5 years "
                               "of this app's own trade outcomes. Blend: average of both. Compare them in the 🤖 AI model tab.")
    min_score = st.slider("Minimum score for a pick", 30, 90, config.DEFAULT_MIN_SCORE)
    top_n = st.slider("Number of picks", 5, 20, 10)
    with_news = st.toggle("Include news sentiment", True)
    with_events = st.toggle("Include corporate actions", True)
    with_timing = st.toggle("Intraday entry/exit timing", True)
    with_smart = st.toggle("Smart-money data (delivery, OI, FII/DII)", True)
    include_smart = st.toggle("Add smart-money points to score", True, disabled=not with_smart,
                              help="Adds -14 to +14 points from institutional footprints. Compare both in the Backtest tab.")
    go_btn = st.button("🔄 Run / refresh analysis", type="primary", width="stretch")
    px_btn = st.button("⚡ Refresh prices only (CMP)", width="stretch",
                       help="Updates current market prices without re-running the full analysis.")
    st.caption("Data: Yahoo Finance (≈15 min delayed), NSE filings, Google News. "
               "Market hours 09:15-15:30 IST (07:45-14:00 Dubai).")
    st.caption("⚠️ Educational screening tool, not investment advice. Rules-based signals can and do lose money. "
               "Paper-trade first and consider a SEBI-registered adviser.")


def _progress_cb(bar):
    def cb(msg, frac):
        bar.progress(min(1.0, frac), text=msg)
    return cb


# Fixed slots: the page must have the same layout on every rerun, otherwise Streamlit treats the tabs as
# new and jumps back to the first tab after a click inside another tab.
progress_slot = st.empty()
notice_slot = st.empty()
if go_btn or "res" not in st.session_state:
    bar = progress_slot.progress(0.0, text="Starting…")
    st.session_state.res = run(exchange, universe_choice, custom, capital, risk_pct, min_score, top_n,
                               with_news, with_events, with_timing, with_smart=with_smart,
                               include_smart=include_smart and with_smart, engine=engine,
                               progress=_progress_cb(bar))
    progress_slot.empty()
    r0 = st.session_state.res
    if "picks" in r0 and not r0["picks"].empty:
        try:
            r0["picks_saved"] = tracker.save_picks(r0["picks"], exchange)
        except StorageError as e:
            r0["picks_saved"] = False
            r0["picks_save_error"] = str(e)
if st.session_state.res.get("picks_save_error"):
    notice_slot.warning(f"Today's picks were not saved: {st.session_state.res['picks_save_error']}")

res = st.session_state.res
if "error" in res:
    st.error(res["error"])
    st.stop()

ranked, picks, regime = res["ranked"], res["picks"], res["regime"]
as_of = ranked["as_of"].iloc[0]


@st.cache_data(ttl=60, show_spinner=False)
def get_quotes(symbols: tuple, exch: str) -> pd.DataFrame:
    return fetch_quotes(list(symbols), exch)


if px_btn:
    get_quotes.clear()
quotes = get_quotes(tuple(ranked["symbol"]), res["exchange"])
q = quotes.set_index("symbol") if not quotes.empty else pd.DataFrame(columns=["cmp", "day_chg_pct", "quote_time"])


def with_live(df: pd.DataFrame) -> pd.DataFrame:
    """Adds CMP, today's change, quote time and an NSE link to a table with a 'symbol' column."""
    out = df.copy()
    out["cmp"] = out["symbol"].map(q["cmp"]).fillna(out.get("close"))
    out["day_chg_%"] = out["symbol"].map(q["day_chg_pct"])
    out["nse"] = out["symbol"].map(nse_quote_url)
    if "entry_trigger" in out:
        def vs_plan(r):
            c = r["cmp"]
            if pd.isna(c):
                return "-"
            if c <= r["stop"]:
                return "❌ Below stop - skip"
            if c < r["entry_trigger"]:
                return f"⏳ Wait - {100 * (r['entry_trigger'] / c - 1):.1f}% below trigger"
            if c <= r["zone_high"]:
                return "✅ In buy zone"
            return "⚠️ Above zone - don't chase"
        out["vs_plan"] = out.apply(vs_plan, axis=1)
    return out


LIVE_COLS = {
    "ai_expected_r": st.column_config.NumberColumn("AI exp. R", format="%+.2f",
                                                   help="AI model's expected profit per trade, in units of risk"),
    "ai_win_prob": st.column_config.NumberColumn("AI win %", format="%.0f%%"),
    "classic_score": st.column_config.NumberColumn("Classic score", format="%.0f"),
    "smart_money": st.column_config.NumberColumn("Smart money", format="%+.0f",
                                                 help="Institutional footprint points (-14 to +14)"),
    "smart_signal": st.column_config.TextColumn("Institutional signal", width="large"),
    "sector_index": st.column_config.TextColumn("Sector index"),
    "sector_trend": st.column_config.TextColumn("Sector trend", help="Rotation of the stock's NSE sector index vs NIFTY"),
    "cmp": st.column_config.NumberColumn("CMP ₹", format="%.2f", help="Current market price (≈15 min delayed)"),
    "day_chg_%": st.column_config.NumberColumn("Today %", format="%+.2f"),
    "nse": st.column_config.LinkColumn("NSE", display_text="Open ↗", help="Open this stock's quote page on NSE"),
    "vs_plan": st.column_config.TextColumn("Now vs plan", width="medium"),
    "close": st.column_config.NumberColumn("Last close ₹", format="%.2f"),
}
qt = quotes["quote_time"].max() if not quotes.empty else "-"
price_note = (f"Prices as of {qt} IST (≈15 min delayed) · market {'OPEN' if market_is_open() else 'closed'} · "
              f"plans use the last completed session ({as_of})")

# ------------------------------------------------------------------ sectors tab
Q_COLORS = {"Leading": "#16a34a", "Weakening": "#d97706", "Lagging": "#dc2626", "Improving": "#2563eb", "-": "#999"}


def render_sectors():
    sec = res.get("sectors") or {}
    t = sec.get("table", pd.DataFrame())
    if t is None or t.empty:
        st.info("Sector data isn't available right now (the sector indices couldn't be downloaded). "
                "Try Run / refresh again in a few minutes.")
        return
    st.subheader("Sector analysis - NSE sectoral indices")
    lead = t[t["quadrant"] == "Leading"]["sector"].tolist()
    impr = t[t["quadrant"] == "Improving"]["sector"].tolist()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Sectors in uptrend", f"{(t['trend'] == 'Uptrend').sum()} / {len(t)}")
    m2.metric("Strongest sector", t.iloc[0]["sector"].replace("NIFTY ", ""), f"{t.iloc[0]['1M %']:+.1f}% 1M")
    m3.metric("Weakest sector", t.iloc[-1]["sector"].replace("NIFTY ", ""), f"{t.iloc[-1]['1M %']:+.1f}% 1M")
    m4.metric("Leading now", str(len(lead)), ", ".join(x.replace("NIFTY ", "") for x in lead[:3]) or "none",
              delta_color="off")
    st.caption("**Rotation** compares each sector with NIFTY 50: 🟢 Leading = outperforming and gaining strength · "
               "🟡 Weakening = still outperforming but losing steam · 🔴 Lagging = underperforming · "
               "🔵 Improving = underperforming but turning up. Money tends to rotate Improving → Leading → "
               "Weakening → Lagging. Best long ideas usually come from Leading and Improving sectors."
               + (f"  \nWatch: **{', '.join(impr)}** are turning up." if impr else ""))

    cols = ["rank", "sector", "nse", "rotation", "score", "trend", "last", "1D %", "1W %", "1M %", "3M %", "6M %",
            "1Y %", "rs_3m", "rsi", "advances", "declines", "pe", "stocks_in_universe", "pct_above_50dma",
            "avg_stock_score", "top_picks", "best_stock"]
    view = t[[c for c in cols if c in t.columns]].dropna(axis=1, how="all")
    pct = {c: st.column_config.NumberColumn(c, format="%+.2f") for c in ["1D %", "1W %", "1M %", "3M %", "6M %", "1Y %"]}
    st.dataframe(view, hide_index=True, width="stretch", column_config={
        **pct,
        "nse": st.column_config.LinkColumn("NSE", display_text="Open ↗", help="Index page on NSE"),
        "rotation": st.column_config.TextColumn("Rotation"),
        "score": st.column_config.ProgressColumn("Sector score", min_value=0, max_value=100, format="%.0f"),
        "last": st.column_config.NumberColumn("Index", format="%.2f"),
        "rs_3m": st.column_config.NumberColumn("vs NIFTY 3M", format="%+.2f",
                                               help="3-month return minus NIFTY 50's 3-month return (percentage points)"),
        "advances": st.column_config.NumberColumn("Adv", help="Stocks up today (NSE live)"),
        "declines": st.column_config.NumberColumn("Dec", help="Stocks down today (NSE live)"),
        "pe": st.column_config.NumberColumn("P/E", format="%.1f"),
        "stocks_in_universe": st.column_config.NumberColumn("In top 100"),
        "pct_above_50dma": st.column_config.NumberColumn("% > 50-DMA", format="%.0f%%",
                                                         help="Of this sector's stocks in your top 100"),
        "avg_stock_score": st.column_config.NumberColumn("Avg stock score", format="%.0f"),
        "top_picks": st.column_config.NumberColumn("Picks today"),
        "best_stock": "Best stock",
    })
    if "advances" not in view.columns:
        st.caption("Advances/declines and P/E come from NSE's live feed, which blocks cloud servers. "
                   "They appear when you run the app on your own computer.")

    left, right = st.columns(2)
    with left:
        st.markdown("**Returns heatmap (%)**")
        r = sec["returns"].copy()
        r.index = [i.replace("NIFTY ", "") for i in r.index]
        zc = r / r.abs().max().replace(0, 1)     # colour each period on its own scale (sign kept)
        hm = go.Figure(go.Heatmap(z=zc.values, x=list(r.columns), y=list(r.index), colorscale="RdYlGn", zmid=0,
                                  zmin=-1, zmax=1, customdata=r.values,
                                  text=[[f"{v:+.1f}" if pd.notna(v) else "" for v in row] for row in r.values],
                                  texttemplate="%{text}", hovertemplate="%{y} %{x}: %{customdata:+.2f}%<extra></extra>",
                                  showscale=False))
        hm.update_layout(height=40 + 26 * len(r), margin=dict(l=10, r=10, t=10, b=10), dragmode=False,
                         yaxis=dict(autorange="reversed", fixedrange=True),
                         xaxis=dict(side="top", fixedrange=True))
        # locked: no accidental zoom/pinch; hover/tap still shows the exact value
        st.plotly_chart(hm, width="stretch", config={"displayModeBar": False, "scrollZoom": False,
                                                      "doubleClick": False})
    with right:
        st.markdown("**Sector rotation vs NIFTY 50 (last ~6 weeks)**")
        fr = go.Figure()
        allx = pd.concat([d["ratio"] for d in sec["rrg"].values()]).dropna()
        ally = pd.concat([d["mom"] for d in sec["rrg"].values()]).dropna()
        pad = 0.5
        x0, x1 = min(allx.min(), 100) - pad, max(allx.max(), 100) + pad
        y0, y1 = min(ally.min(), 100) - pad, max(ally.max(), 100) + pad
        for (xa, xb, ya, yb, colr, lab, lx, ly) in [
            (100, x1, 100, y1, "rgba(22,163,74,0.08)", "LEADING", x1, y1),
            (100, x1, y0, 100, "rgba(217,119,6,0.08)", "WEAKENING", x1, y0),
            (x0, 100, y0, 100, "rgba(220,38,38,0.08)", "LAGGING", x0, y0),
            (x0, 100, 100, y1, "rgba(37,99,235,0.08)", "IMPROVING", x0, y1)]:
            fr.add_shape(type="rect", x0=xa, x1=xb, y0=ya, y1=yb, fillcolor=colr, line_width=0, layer="below")
            fr.add_annotation(x=lx, y=ly, text=lab, showarrow=False, font=dict(size=11, color="#888"),
                              xanchor="right" if lx == x1 else "left", yanchor="top" if ly == y1 else "bottom")
        qmap = t.set_index("sector")["quadrant"]
        for name, d in sec["rrg"].items():
            d = d.dropna()
            if d.empty:
                continue
            colr = Q_COLORS.get(qmap.get(name, "-"), "#999")
            short = name.replace("NIFTY ", "")
            fr.add_trace(go.Scatter(x=d["ratio"], y=d["mom"], mode="lines", line=dict(color=colr, width=1),
                                    opacity=0.5, showlegend=False, hoverinfo="skip"))
            fr.add_trace(go.Scatter(x=[d["ratio"].iloc[-1]], y=[d["mom"].iloc[-1]], mode="markers+text",
                                    marker=dict(color=colr, size=9), text=[short], textposition="top center",
                                    textfont=dict(size=10), showlegend=False,
                                    hovertemplate=f"{short}<br>RS-ratio %{{x:.2f}}<br>RS-momentum %{{y:.2f}}<extra></extra>"))
        fr.update_layout(height=40 + 26 * len(t), margin=dict(l=10, r=10, t=10, b=10),
                         xaxis=dict(title="Relative strength (100 = same as NIFTY)", range=[x0, x1], zeroline=False),
                         yaxis=dict(title="Momentum of relative strength", range=[y0, y1], zeroline=False))
        if "rrg_ver" not in st.session_state:
            st.session_state.rrg_ver = 0
        st.plotly_chart(fr, width="stretch", key=f"rrg_{st.session_state.rrg_ver}",
                        config={"displayModeBar": True, "displaylogo": False, "scrollZoom": False,
                                "doubleClick": "reset",
                                "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d", "toImage"]})
        if st.button("↺ Reset chart to normal size", key="rrg_reset"):
            st.session_state.rrg_ver += 1
            st.rerun()
        st.caption("Drag on the chart to zoom into a crowded area. Double-click (double-tap on phone) or use the "
                   "reset button to go back to the normal view.")

    st.markdown("#### Drill into a sector")
    choice = st.selectbox("Sector", t["sector"].tolist(), key="sector_pick")
    row = t.set_index("sector").loc[choice]
    c1, c2 = st.columns([3, 2])
    with c1:
        h = sec["hist"].get(choice)
        nifty = sec.get("nifty")
        if h is not None and nifty is not None:
            a = h["close"].tail(252)
            b = nifty["close"].reindex(a.index).ffill()
            fc = go.Figure()
            fc.add_trace(go.Scatter(x=a.index, y=100 * a / a.iloc[0], name=choice, line=dict(color=ACCENT, width=2)))
            fc.add_trace(go.Scatter(x=b.index, y=100 * b / b.iloc[0], name="NIFTY 50",
                                    line=dict(color="#888", width=1.5, dash="dot")))
            fc.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), yaxis_title="Growth of 100 (1 year)",
                             legend=dict(orientation="h", y=1.08), title=f"{choice} vs NIFTY 50")
            st.plotly_chart(fc, width="stretch")
    with c2:
        st.metric("Rotation", row["rotation"])
        st.metric("Sector score", f"{row['score']:.0f} / 100", row["trend"], delta_color="off")
        st.metric("3M vs NIFTY", f"{row['rs_3m']:+.1f} pts")
        st.link_button(f"Open {choice} on NSE ↗", row["nse"], width="stretch")
        st.caption(f"Data: Yahoo ticker {sec.get('used', {}).get(choice, '-')}")
    stocks = ranked[ranked["sector_index"] == choice]
    if stocks.empty:
        st.info("None of your top-100 stocks are mapped to this index.")
    else:
        st.markdown(f"**Your top-100 stocks in {choice}** ({len(stocks)})")
        sv = with_live(stocks)[["symbol", "nse", "company", "cmp", "day_chg_%", "score", "trend", "momentum",
                                "rel_strength", "rsi", "setup", "entry_trigger", "stop"]]
        st.dataframe(sv, hide_index=True, width="stretch", column_config={
            **LIVE_COLS, "score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f"),
            "entry_trigger": st.column_config.NumberColumn("Buy above", format="₹%.2f"),
            "stop": st.column_config.NumberColumn("Stop", format="₹%.2f")})
    st.caption("Stocks are matched to the nearest NSE sectoral index using NSE's industry classification "
               "(e.g. Capital Goods and Telecom → NIFTY INFRA, Chemicals → NIFTY COMMODITIES).")


# ------------------------------------------------------------------ smart money tab
def render_smart():
    sm = res.get("smart") or {}
    st.subheader("Smart money - what institutions are doing")
    reg = sm.get("regime") or {}
    stat = sm.get("status") or {}
    if not stat:
        st.info("Smart-money data is switched off in the sidebar.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Institutional regime", reg.get("label", "Unknown"))
    if "fii_long_pct" in reg:
        c2.metric("FII index futures long", f"{reg['fii_long_pct']:.1f}%", f"{reg['fii_long_chg5']:+.1f} pts (5d)")
        c3.metric("vs last 60 sessions", f"{reg['fii_long_pctile']:.0f}th pct", delta_color="off")
    if "fii_5d" in reg:
        c4.metric("FII / DII net (recent)", f"₹{reg['fii_5d']:,.0f} cr", f"DII ₹{reg['dii_5d']:,.0f} cr",
                  delta_color="off")
    for d in reg.get("detail", []):
        st.markdown(f"- {d}")
    if reg.get("label") == "Cautious":
        st.warning(f"Institutions look defensive. {reg.get('size')}.")
    st.caption(f"Smart-money points are **{'included in' if res.get('include_smart') else 'NOT included in'}** "
               "the stock scores (change this in the sidebar).")

    left, right = st.columns(2)
    part = sm.get("participant")
    with left:
        st.markdown("**FII positioning in index futures (% of contracts long)**")
        if part is None or part.empty:
            st.info("Not available - NSE's participant file couldn't be downloaded from this server.")
        else:
            lp = part["fii_long_pct"]
            fp = go.Figure(go.Scatter(x=lp.index, y=lp.values, line=dict(color=ACCENT, width=2), name="FII long %"))
            for q, lab in [(0.3, "30th pct"), (0.7, "70th pct")]:
                fp.add_hline(y=float(lp.quantile(q)), line_dash="dot", line_color="#999", annotation_text=lab)
            fp.update_layout(height=300, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="% long")
            st.plotly_chart(fp, width="stretch")
            st.caption("Rising = foreign funds adding bullish bets on the index. Very low readings mean they are heavily "
                       "short, which can also fuel sharp short-covering rallies.")
    flows = sm.get("flows")
    with right:
        st.markdown("**FII / DII net cash buying (₹ crore)**")
        if flows is None or flows.empty:
            st.info("No FII/DII history yet. NSE's live FII/DII feed blocks most cloud servers. When it is reachable "
                    "(e.g. running on your own computer) each day's figure is saved to your storage and the "
                    "history builds up here.")
        else:
            ff = go.Figure()
            xd = [d.strftime("%d %b") for d in flows.index]
            ff.add_trace(go.Bar(x=xd, y=flows["fii_net"], name="FII", marker_color="#2563eb"))
            ff.add_trace(go.Bar(x=xd, y=flows["dii_net"], name="DII", marker_color="#f59e0b"))
            ff.update_layout(barmode="group", height=300, margin=dict(l=10, r=10, t=10, b=10),
                             legend=dict(orientation="h", y=1.1))
            st.plotly_chart(ff, width="stretch")

    st.markdown("#### Institutional footprint by stock")
    tbl = sm.get("table")
    if tbl is None or tbl.empty:
        st.info("Delivery and open-interest data couldn't be downloaded from NSE on this server, so stock-level "
                "smart-money scores are unavailable. Scores fall back to the technical engine only.")
    else:
        view = with_live(ranked[["symbol", "company", "score", "close"]]).merge(
            tbl.drop(columns=["smart_signal"]).rename_axis("symbol").reset_index(), on="symbol", how="left")
        view["smart_signal"] = view["symbol"].map(tbl["smart_signal"])
        f = st.radio("Show", ["All", "Accumulation / long build-up", "Distribution / short build-up"],
                     horizontal=True, key="smart_filter")
        if f.startswith("Accum"):
            view = view[view["smart_money"] > 0]
        elif f.startswith("Distr"):
            view = view[view["smart_money"] < 0]
        cols = ["symbol", "nse", "company", "cmp", "smart_money", "smart_signal", "deliv_pct", "deliv_pct_avg20",
                "deliv_ratio", "price_chg_3d_%", "oi_signal", "oi_chg_3d_%", "score"]
        st.dataframe(view.sort_values("smart_money", ascending=False)[cols], hide_index=True, width="stretch",
                     height=520, column_config={
                         **LIVE_COLS,
                         "deliv_pct": st.column_config.NumberColumn("Delivery % today", format="%.1f"),
                         "deliv_pct_avg20": st.column_config.NumberColumn("Delivery % (20d avg)", format="%.1f"),
                         "deliv_ratio": st.column_config.NumberColumn("Delivered qty vs normal", format="%.2fx",
                                                                      help="Last 3 days' delivered shares vs the prior 20-day average"),
                         "price_chg_3d_%": st.column_config.NumberColumn("Price 3d %", format="%+.2f"),
                         "oi_signal": "F&O open interest",
                         "oi_chg_3d_%": st.column_config.NumberColumn("OI 3d %", format="%+.1f"),
                         "score": st.column_config.ProgressColumn("Total score", min_value=0, max_value=100, format="%.0f"),
                     })
    with st.expander("How the smart-money score works"):
        st.markdown(f"""
* **Delivery (−6 to +8)**: compares delivered shares over the last 3 days with the prior 20-day average.
  * Price up with delivery 1.5x normal or more: **+8**. 1.2x or more: **+5**. Above normal: **+2**.
  * Price down with heavy delivery means distribution: **−3 to −6**.
* **Futures open interest, 3 sessions (−6 to +6)**:
  * Long build-up (price ↑, OI ↑): **+6**
  * Short covering (price ↑, OI ↓): **+3**
  * Long unwinding (price ↓, OI ↓): **−3**
  * Short build-up (price ↓, OI ↑): **−6**
* The two are added together, capped at ±{14}, and added to the technical score when the sidebar switch is on.
* **Institutional regime**: combines the FII index-futures long % (direction over 5 days, and where it sits in its own
  60-session range) with recent FII and DII net cash flows. It sets a position-size suggestion; it doesn't change stock scores.
* Use the **Backtest** tab's comparison to check whether these points actually improve the picks.
""")
    st.markdown("**Data sources**")
    st.dataframe(pd.DataFrame({"Source": list(stat.keys()), "Status": list(stat.values())}), hide_index=True,
                 width="stretch")


# ------------------------------------------------------------------ AI model tab
ENGINE_COLORS = {"Classic rules": "#888888", "AI model": "#2563eb", "Blend": "#16a34a"}


def render_ai():
    st.subheader("🤖 AI scoring engine")
    st.markdown(
        "A gradient-boosted tree model learns from about **45 measurements per stock per day** (momentum, "
        "volatility, volume, pullbacks, strength vs index and sector, market regime). It learns which setups "
        "actually paid off under **this app's own trade plan**: buy above the trigger, ATR stop, T1/T2, "
        "10-day time stop, after costs. It predicts **expected R per trade** and **win probability**.")
    if res.get("ai_error"):
        st.error(res["ai_error"])
    live = res.get("ai_live")
    eng = res.get("engine", "Classic rules")
    c1, c2, c3 = st.columns(3)
    c1.metric("Engine ranking today's picks", eng)
    if live:
        c2.metric("Training rows", f"{live['train_rows']:,}")
        c3.metric("Trained on data up to", str(pd.Timestamp(live["train_end"]).date()))
        imp = live.get("importance")
        if imp is not None and len(imp):
            st.markdown("**What the model relies on most** (drop in predictive power when the feature is scrambled)")
            top = imp.head(15)[::-1]
            labels = [ml.FEATURE_LABELS.get(c[:-3] if c.endswith("_rk") else c, c) + (" (rank)" if c.endswith("_rk") else "")
                      for c in top.index]
            fi = go.Figure(go.Bar(x=top.values, y=labels, orientation="h", marker_color="#2563eb"))
            fi.update_layout(height=420, margin=dict(l=10, r=10, t=10, b=10), xaxis_title="importance",
                             dragmode=False, xaxis=dict(fixedrange=True), yaxis=dict(fixedrange=True))
            st.plotly_chart(fi, width="stretch", config={"displayModeBar": False})
    else:
        st.info("Choose **AI model** or **Blend** as the scoring engine in the sidebar and click Run / refresh to "
                "score today's stocks with the model. You can run the validation below either way.")

    st.divider()
    st.markdown("#### Does it beat the classic rules? (walk-forward, out-of-sample)")
    st.caption("The model is trained only on the past, predicts the next quarter, then retrains, over roughly the last "
               "2 years. There is an 11-session gap between training and test data so future prices can't leak in. "
               "All three engines are tested on exactly the same days with the same trade simulator and costs. "
               "The first run downloads 5 years of prices and takes about 1-2 minutes.")
    if st.button("▶️ Run walk-forward validation", type="primary"):
        bar = st.progress(0.0, text="Building features and labels…")
        syms, exch = res["daily5_key"]
        d5 = split_partial_session(fetch_daily(list(syms) + [config.BENCHMARK[exch]], exch, period="5y",
                                               ttl_min=60 * 6))
        b5 = d5.pop(config.BENCHMARK[exch], None)
        st.session_state.ai_val = ml.validate(d5, b5, res["universe_df"], top_n, min_score,
                                              progress=lambda f: bar.progress(min(1.0, f), text="Training and testing…"))
        bar.empty()
    v = st.session_state.get("ai_val")
    if not v:
        return
    if "error" in v:
        st.warning(v["error"])
        return
    st.caption(f"Out-of-sample window: {pd.Timestamp(v['oos_start']).date()} to {pd.Timestamp(v['oos_end']).date()} · "
               f"{v['retrains']} retrains · last model trained on {v['train_rows_last']:,} rows")
    rows = []
    for name, s_ in v["results"].items():
        n = s_.get("trades", 0)
        rows.append({"Engine": name, "Trades": n,
                     "Win rate": f"{s_['win_rate']:.0%}" if n else "-",
                     "Expectancy (R/trade)": round(s_["expectancy_r"], 3) if n else None,
                     "Total R": round(s_.get("total_r", 0), 1),
                     "Profit factor": round(s_["profit_factor"], 2) if n and pd.notna(s_.get("profit_factor")) else None,
                     "Max drawdown (R)": round(s_["max_drawdown_r"], 1) if n else None})
    tbl = pd.DataFrame(rows)
    st.dataframe(tbl, hide_index=True, width="stretch")

    ex = {r["Engine"]: r["Expectancy (R/trade)"] for r in rows if r["Expectancy (R/trade)"] is not None}
    if ex and "Classic rules" in ex:
        d = v["diag"]
        ic, hit = d.get("ic_mean", 0.0), d.get("ic_hit", 0.0)
        skill = ic >= 0.03 and hit >= 0.55
        best_ai = max(["AI model", "Blend"], key=lambda k: ex.get(k, -9))
        gain = ex.get(best_ai, -9) - ex["Classic rules"]
        if skill and gain >= 0.03:
            st.success(f"**{best_ai} beat the classic rules by {gain:+.3f} R per trade** over this window, and the model's "
                       f"predictions lined up with real outcomes on {hit:.0%} of days (IC {ic:.3f}). "
                       f"Reasonable evidence to use **{best_ai}**; keep re-checking monthly.")
        elif gain >= 0.03:
            st.info(f"{best_ai} did {gain:+.3f} R per trade better than the classic rules, but the model's day-to-day "
                    f"predictions barely matched outcomes (IC {ic:.3f}), so the advantage may be luck. "
                    "Not enough evidence to switch yet.")
        elif skill:
            st.info(f"The model ranks stocks somewhat better than chance (IC {ic:.3f}, right on {hit:.0%} of days), but "
                    f"that **didn't turn into better trades than the classic rules** over this window "
                    f"(best AI option {gain:+.3f} R per trade). Stick with **Classic rules** for now.")
        else:
            st.warning(f"No evidence the AI model adds value here: weak prediction signal (IC {ic:.3f}) and no gain over "
                       f"the classic rules ({gain:+.3f} R per trade). Stick with **Classic rules**.")

    left, right = st.columns(2)
    with left:
        st.markdown("**Cumulative R by engine (out-of-sample)**")
        fe = go.Figure()
        for name, tr in v["trades"].items():
            if tr is None or tr.empty:
                continue
            cl = tr[tr["exit_date"].notna()].sort_values("exit_date")
            eq = cl.set_index("exit_date")["r_multiple"].cumsum()
            fe.add_trace(go.Scatter(x=eq.index, y=eq.values, name=name,
                                    line=dict(color=ENGINE_COLORS.get(name, "#999"), width=2)))
        fe.update_layout(height=340, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="Cumulative R",
                         legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fe, width="stretch")
    with right:
        st.markdown("**Does a higher prediction mean a better trade?**")
        dec = v["diag"].get("deciles")
        if dec is not None and len(dec):
            colors = ["#dc2626" if m < 0 else "#16a34a" for m in dec["mean"]]
            fd = go.Figure(go.Bar(x=[f"D{i}" for i in dec.index], y=dec["mean"], marker_color=colors,
                                  customdata=dec["win_rate"] * 100,
                                  hovertemplate="%{x}: avg %{y:+.3f} R, win %{customdata:.0f}%<extra></extra>"))
            fd.update_layout(height=340, margin=dict(l=10, r=10, t=10, b=10), dragmode=False,
                             xaxis=dict(title="Predicted-R decile (D1 = lowest, D10 = highest)", fixedrange=True),
                             yaxis=dict(title="Actual avg R per trade", fixedrange=True))
            st.plotly_chart(fd, width="stretch", config={"displayModeBar": False})
            st.caption("If the model has real skill, the bars should rise from left to right. A flat or random pattern "
                       "means it can't tell good setups from bad ones.")

    with st.expander("Honest notes on this model"):
        st.markdown("""
* **Out-of-sample only.** Every result above comes from data the model had not been trained on at the time.
* **Same costs, same rules.** About 0.15% round-trip costs are included, using the same stop, targets and time stop as the classic engine.
* **Survivorship bias.** The test uses today's index members, which flatters all three engines slightly (it applies to each equally).
* **Markets change.** Patterns that worked in the last two years can fade. The model retrains daily on the latest data, but re-run this validation every month or so. Switch back to *Classic rules* or *Blend* if the AI's edge disappears.
* **Leakage check.** During development the same pipeline was run on pure random-walk prices. It correctly found no edge there, so a clearly positive result on real data isn't an artefact of future data leaking into training.
* **Smart money and news are separate.** They are added on top of whichever engine you choose. The model itself learns only from prices and volumes, because only those have years of free history.
""")


# ------------------------------------------------------------------ header
c1, c2, c3, c5, c4 = st.columns(5)
c5.metric("Institutions", (res.get("smart") or {}).get("regime", {}).get("label", "-"))
c1.metric(f"{config.BENCHMARK_NAME[res['exchange']]}", f"{regime.get('index_close', float('nan')):,.0f}",
          f"{100 * regime.get('index_chg', 0):+.2f}%")
c2.metric("Market regime", regime["label"])
c3.metric("Breadth (> 50-DMA)", f"{regime['breadth']:.0f}%")
c4.metric("Data as of", str(as_of))
st.caption(f"Universe: {res['universe_source']} · Corporate actions: {res['events_source']} · "
           f"Trades & picks saved to: {storage.label()}")
st.caption("💹 " + price_note)
if regime["label"] == "Bearish":
    st.error("Market regime is bearish - long setups fail more often. Consider half position sizes or staying in cash.")
elif regime["label"] == "Choppy":
    st.info("Market is choppy - be selective, take partial profits early. " + regime.get("detail", ""))

TAB_NAMES = ["🏆 Top picks", "📊 All 100 stocks", "🏭 Sectors", "🏦 Smart money", "🤖 AI model", "📈 Charts",
             "📰 News & corporate actions", "📒 Trade tracker", "🧪 Backtest", "ℹ️ How it works"]
T = dict(zip(["picks", "universe", "sectors", "smart", "ai", "charts", "news", "tracker", "backtest", "help"],
             st.tabs(TAB_NAMES)))

# ------------------------------------------------------------------ TAB 1: top picks
with T['picks']:
    st.subheader(f"Top {len(picks)} for the next session")
    st.caption(f"Ranked by: **{res.get('engine', 'Classic rules')}**"
               + (" · AI columns show the model's expected R and win probability" if res.get("ai_live") else ""))
    if res.get("ai_error"):
        st.warning(res["ai_error"])
    if picks.empty:
        st.warning("No stock passed the minimum score and filters today. Lower the minimum score or stay in cash.")
    else:
        live_picks = with_live(picks)
        show = ["rank", "symbol", "nse", "company", "cmp", "day_chg_%", "vs_plan", "score", "ai_expected_r",
                "ai_win_prob", "classic_score", "smart_money",
                "smart_signal", "setup", "entry_trigger",
                "entry_zone", "stop", "t1", "t2", "qty", "risk_rs", "entry_window", "exit_window", "news_sentiment",
                "events", "sector_index", "sector_trend", "close"]
        show = [c for c in show if c in live_picks.columns and not live_picks[c].isna().all()]
        st.dataframe(
            live_picks[show], hide_index=True, width="stretch",
            column_config={**LIVE_COLS,
                "score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f"),
                "entry_trigger": st.column_config.NumberColumn("Buy above", format="₹%.2f"),
                "entry_zone": "Entry zone (don't chase above)",
                "stop": st.column_config.NumberColumn("Stop loss", format="₹%.2f"),
                "t1": st.column_config.NumberColumn("Target 1", format="₹%.2f"),
                "t2": st.column_config.NumberColumn("Target 2", format="₹%.2f"),
                "risk_rs": st.column_config.NumberColumn("Risk ₹", format="₹%.0f"),
                "entry_window": "Best entry (IST)", "exit_window": "Best exit (IST)",
                "news_sentiment": st.column_config.NumberColumn("News", format="%+.2f"),
            })
        b1, b2 = st.columns([1, 1])
        if b1.button("➕ Add all picks to my trade tracker (as Planned)"):
            try:
                n = tracker.add_planned(picks, res["exchange"])
                st.success(f"Added {n} planned trades - see the Trade tracker tab.")
            except StorageError as e:
                st.error(str(e))
        b2.download_button("⬇️ Download picks (CSV)", picks.drop(columns=["why"], errors="ignore").to_csv(index=False),
                           file_name=f"top_picks_{as_of}.csv", mime="text/csv")

        st.markdown("#### Why each stock, and how to trade it")
        for _, r in picks.iterrows():
            with st.expander(f"#{r['rank']}  {r['symbol']} - {r['company']}  ·  score {r['score']:.0f}  ·  {r['setup']}"):
                a, b = st.columns([3, 2])
                with a:
                    st.markdown("**Why it was picked**")
                    for w in r["why"]:
                        st.markdown(f"- {w}")
                    if r.get("events"):
                        st.warning(f"Upcoming: {r['events']}")
                    if r.get("news_sentiment", 0) <= -0.3:
                        st.warning("Recent news flow is negative - check headlines before entering.")
                with b:
                    st.markdown("**Trade plan (swing, 2-10 days)**")
                    st.markdown(
                        f"- **Buy above:** ₹{r['entry_trigger']:,.2f} (zone {r['entry_zone']})\n"
                        f"- **Stop loss:** ₹{r['stop']:,.2f}  (risk ₹{r['risk_per_share']:,.2f}/share)\n"
                        f"- **Target 1:** ₹{r['t1']:,.2f}  ·  **Target 2:** ₹{r['t2']:,.2f}\n"
                        f"- **Quantity:** {r['qty']} shares (≈₹{r['capital_needed']:,.0f}, risk ₹{r['risk_rs']:,.0f})")
                if "entry_note" in r:
                    st.markdown(f"**⏱ When to enter ({r['entry_window']} IST):** {r['entry_note']}")
                    st.markdown(f"**🏁 When to exit ({r['exit_window']} IST):** {r['exit_note']}")
                    st.caption(r.get("orb", ""))

# ------------------------------------------------------------------ TAB 2: universe
with T['universe']:
    st.subheader("Full universe ranked by score")
    cols = ["symbol", "nse", "company", "sector_index", "sector_trend", "cmp", "day_chg_%", "close", "score", "trend", "momentum", "rel_strength",
            "breakout", "volume", "strength", "penalty", "rsi", "adx", "vol_ratio", "atr_%", "traded_value_cr",
            "setup", "events"]
    st.dataframe(with_live(ranked)[cols], hide_index=True, width="stretch", height=600,
                 column_config={**LIVE_COLS, "score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100,
                                                                         format="%.0f"),
                                "traded_value_cr": st.column_config.NumberColumn("Avg value ₹cr", format="%.0f")})
    st.markdown("**Weakest 10 (avoid / exit longs)**")
    st.dataframe(with_live(ranked.tail(10))[["symbol", "nse", "company", "cmp", "day_chg_%", "score", "rsi",
                                             "trend"]][::-1], hide_index=True, width="stretch",
                 column_config=LIVE_COLS)

# ------------------------------------------------------------------ TAB 3: charts
with T["sectors"]:
    render_sectors()

with T["smart"]:
    render_smart()

with T["ai"]:
    render_ai()

with T['charts']:
    syms = list(ranked["symbol"])
    default = picks["symbol"].iloc[0] if not picks.empty else syms[0]
    sym = st.selectbox("Stock", syms, index=syms.index(default))
    f = res["feats"][sym].tail(250)
    row = ranked.set_index("symbol").loc[sym]
    k1, k2, k3 = st.columns([1, 1, 1])
    k1.metric("CMP", f"₹{q['cmp'].get(sym, row['close']):,.2f}",
              f"{q['day_chg_pct'].get(sym, 0):+.2f}% today" if sym in q.index else None)
    k2.metric("Buy above / Stop", f"₹{row['entry_trigger']:,.2f}", f"stop ₹{row['stop']:,.2f}", delta_color="off")
    k3.link_button(f"Open {sym} on NSE ↗", nse_quote_url(sym), width="stretch")

    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.6, 0.2, 0.2], vertical_spacing=0.03)
    fig.add_trace(go.Candlestick(x=f.index, open=f["open"], high=f["high"], low=f["low"], close=f["close"],
                                 name=sym, increasing_line_color=UP, decreasing_line_color=DOWN), 1, 1)
    for col, colr in [("ema20", "#f59e0b"), ("ema50", ACCENT), ("ema200", "#7c3aed")]:
        fig.add_trace(go.Scatter(x=f.index, y=f[col], name=col.upper(), line=dict(width=1.3, color=colr)), 1, 1)
    for lvl, name, colr in [(row["entry_trigger"], "Buy above", ACCENT), (row["stop"], "Stop", DOWN),
                            (row["t1"], "T1", UP), (row["t2"], "T2", UP)]:
        fig.add_hline(y=lvl, line_dash="dot", line_color=colr, annotation_text=f"{name} {lvl:,.2f}",
                      annotation_position="right", row=1, col=1)
    fig.add_trace(go.Bar(x=f.index, y=f["volume"], name="Volume",
                         marker_color=[UP if c >= o else DOWN for c, o in zip(f["close"], f["open"])]), 2, 1)
    fig.add_trace(go.Scatter(x=f.index, y=f["rsi"], name="RSI", line=dict(color=ACCENT, width=1.3)), 3, 1)
    fig.add_hline(y=70, line_dash="dot", line_color="#999", row=3, col=1)
    fig.add_hline(y=30, line_dash="dot", line_color="#999", row=3, col=1)
    fig.update_layout(height=720, xaxis_rangeslider_visible=False, margin=dict(l=10, r=80, t=30, b=10),
                      legend=dict(orientation="h", y=1.02), title=f"{sym} - daily")
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    st.plotly_chart(fig, width="stretch")

    st.markdown("#### Intraday (15-min) with VWAP and opening range")
    intra = fetch_intraday(sym, res["exchange"])
    if intra.empty:
        st.info("Intraday data not available right now.")
    else:
        days = sorted(set(intra.index.date))
        last_days = intra[pd.Index(intra.index.date).isin(days[-5:])]
        vw = vwap_intraday(last_days)
        fi = go.Figure()
        fi.add_trace(go.Candlestick(x=last_days.index, open=last_days["open"], high=last_days["high"],
                                    low=last_days["low"], close=last_days["close"], name=sym,
                                    increasing_line_color=UP, decreasing_line_color=DOWN))
        fi.add_trace(go.Scatter(x=last_days.index, y=vw, name="VWAP", line=dict(color="#f59e0b", width=1.3)))
        today = last_days[last_days.index.date == days[-1]]
        if len(today) >= 2:
            fi.add_hline(y=today.iloc[:2]["high"].max(), line_dash="dot", line_color=UP,
                         annotation_text="30-min opening range high")
            fi.add_hline(y=today.iloc[:2]["low"].min(), line_dash="dot", line_color=DOWN,
                         annotation_text="30-min opening range low")
        fi.update_layout(height=420, xaxis_rangeslider_visible=False, margin=dict(l=10, r=10, t=30, b=10))
        fi.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"]), dict(bounds=[15.5, 9.25], pattern="hour")])
        st.plotly_chart(fi, width="stretch")

        t = res["timing"].get(sym) or analyse(intra)
        if t.get("available"):
            adv = timing_advice(t, row["setup"])
            st.markdown(f"**When this stock usually makes its low and high** (last {t['sessions']} sessions)")
            dist = pd.DataFrame({"Day's LOW made here": t["low_dist"], "Day's HIGH made here": t["high_dist"]}).fillna(0) * 100
            fd = go.Figure()
            fd.add_trace(go.Bar(x=dist.index, y=dist["Day's LOW made here"], name="Day's low (buy zone)", marker_color=UP))
            fd.add_trace(go.Bar(x=dist.index, y=dist["Day's HIGH made here"], name="Day's high (sell zone)", marker_color=DOWN))
            fd.update_layout(barmode="group", height=320, yaxis_title="% of sessions", xaxis_title="15-min slot (IST)",
                             margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=1.1))
            st.plotly_chart(fd, width="stretch")
            st.markdown(f"**Entry:** {adv['entry_note']}")
            st.markdown(f"**Exit:** {adv['exit_note']}")

# ------------------------------------------------------------------ TAB 4: news & corporate actions
with T['news']:
    left, right = st.columns([3, 2])
    with left:
        nsym = st.selectbox("News for", list(ranked["symbol"]), key="newsym",
                            index=list(ranked["symbol"]).index(default))
        comp = ranked.set_index("symbol").loc[nsym, "company"]
        n = res["news"].get(nsym)
        if n is None:
            n = fetch_news(comp, nsym)
        if n.empty:
            st.info("No headlines in the last 7 days.")
        for _, a in n.iterrows():
            icon = "🟢" if a["sentiment"] > 0.2 else ("🔴" if a["sentiment"] < -0.2 else "⚪")
            when = a["published"].tz_convert("Asia/Kolkata").strftime("%d %b %H:%M") if pd.notna(a["published"]) else ""
            st.markdown(f"{icon} [{a['title']}]({a['link']})  \n<small>{a['source']} · {when} IST</small>",
                        unsafe_allow_html=True)
        st.markdown("#### Market headlines")
        for _, a in market_news(8).iterrows():
            st.markdown(f"- [{a['title']}]({a['link']}) <small>({a['source']})</small>", unsafe_allow_html=True)
    with right:
        st.markdown("#### Upcoming corporate actions & board meetings")
        ev = res["events"]
        if ev.empty:
            st.info("No events found (or the NSE site was unreachable).")
        else:
            ev = ev.copy()
            ev["date"] = pd.to_datetime(ev["date"]).dt.date
            st.dataframe(ev, hide_index=True, width="stretch", height=550)
        st.caption("Ex-dividend: price drops by roughly the dividend on the ex-date. Results day: large gaps either way - "
                   "most swing traders avoid holding new positions into results.")

# ------------------------------------------------------------------ TAB 5: tracker
def render_tracker():
    st.subheader("My trades")
    st.caption(f"Edit status to Open when you enter, Closed (with exit price) when you exit, then click Save. "
               f"Saved to: {storage.label()}.")
    try:
        trades = tracker.load_trades()
    except StorageError as e:
        st.error(str(e))
        return
    last_px = {s: float(f["close"].iloc[-1]) for s, f in res["feats"].items()}
    last_px.update({s: float(v) for s, v in q["cmp"].items() if pd.notna(v)})
    edited = st.data_editor(trades, num_rows="dynamic", width="stretch", hide_index=True,
                            column_config={"status": st.column_config.SelectboxColumn(
                                options=["Planned", "Open", "Closed", "Cancelled"])})
    if st.button("💾 Save trades"):
        try:
            tracker.save_trades(edited)
            st.success("Saved.")
        except StorageError as e:
            st.error(str(e))
    live = tracker.live_status(edited, last_px)
    if not live.empty:
        st.markdown("**Live status vs plan**")
        live["nse"] = live["symbol"].map(lambda s: nse_quote_url(s) if isinstance(s, str) and s else None)
        st.dataframe(live[["symbol", "nse", "status", "qty", "entry", "stop", "t1", "t2", "ltp", "pnl_rs", "pnl_%",
                           "action"]], hide_index=True, width="stretch",
                     column_config={"nse": LIVE_COLS["nse"],
                                    "ltp": st.column_config.NumberColumn("CMP ₹", format="%.2f")})
        booked = live[live["status"].isin(["Open", "Closed"])]
        st.metric("Total P&L (open + closed)", f"₹{booked['pnl_rs'].sum():,.0f}")

    st.divider()
    st.subheader("How past recommendations performed")
    try:
        hist = tracker.load_picks()
    except StorageError as e:
        st.error(str(e))
        return
    hist = hist[hist["exchange"] == res["exchange"]]
    if hist.empty:
        st.info("Picks are saved every time you run the analysis. Come back after a few sessions.")
        return
    ev_p = tracker.evaluate_picks(hist, res["daily"])
    if ev_p.empty:
        return
    if "r_multiple" in ev_p:
        done = ev_p[ev_p["r_multiple"].notna()]
        if not done.empty:
            m1, m2, m3 = st.columns(3)
            m1.metric("Triggered picks", len(done))
            m2.metric("Win rate", f"{(done['r_multiple'] > 0).mean():.0%}")
            m3.metric("Avg R per trade", f"{done['r_multiple'].mean():+.2f}")
    st.dataframe(ev_p, hide_index=True, width="stretch")


with T['tracker']:
    render_tracker()

# ------------------------------------------------------------------ TAB 6: backtest
with T['backtest']:
    st.subheader("Backtest the daily top-N rule")
    st.caption("Tests the technical engine on the last N trading days of the current universe "
               "(news/events not included). Includes ~0.15% round-trip costs. "
               "Note: uses today's index members, so results are somewhat optimistic (survivorship bias).")
    lb = st.slider("Days to test", 60, 250, 200, 10)
    if st.button("▶️ Run backtest"):
        with st.spinner("Simulating…"):
            tr, stats = backtest.run_backtest(res["feats"], res["total"], top_n, min_score, lb)
        if not stats.get("trades"):
            st.warning("No trades generated - lower the minimum score.")
        else:
            k = st.columns(5)
            k[0].metric("Trades", stats["trades"])
            k[1].metric("Win rate", f"{stats['win_rate']:.0%}")
            k[2].metric("Expectancy", f"{stats['expectancy_r']:+.2f} R")
            k[3].metric("Profit factor", f"{stats['profit_factor']:.2f}")
            k[4].metric("Max drawdown", f"{stats['max_drawdown_r']:.1f} R")
            closed = tr[tr["exit_date"].notna()].sort_values("exit_date")
            eq = closed.set_index("exit_date")["r_multiple"].cumsum()
            fe = go.Figure(go.Scatter(x=eq.index, y=eq.values, line=dict(color=ACCENT), fill="tozeroy"))
            fe.update_layout(height=320, yaxis_title="Cumulative R", margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fe, width="stretch")
            st.caption(f"1R = the amount risked per trade (₹{capital * risk_pct / 100:,.0f} at your settings), "
                       f"so total ≈ ₹{stats['total_r'] * capital * risk_pct / 100:,.0f} before taxes.")
            st.dataframe(tr, hide_index=True, width="stretch")

    st.divider()
    st.markdown("#### Does smart money improve the picks?")
    st.caption("Downloads delivery and open-interest history from NSE for the chosen number of sessions, then runs "
               "the same backtest twice over the same days: technical score only vs technical + smart-money points. "
               "The first run downloads one file per day per source, so it can take a minute or two.")
    sm_days = st.slider("Sessions of smart-money history", 40, 250, 120, 10)
    if st.button("⚖️ Compare with vs without smart money"):
        from trader import smartmoney
        bar = st.progress(0.0, text="Downloading NSE history…")
        fields, oi = smartmoney.load_panels(list(ranked["symbol"]), n_days=sm_days,
                                            progress=lambda f: bar.progress(min(1.0, f), text="Downloading NSE history…"))
        bar.empty()
        pts_hist, _ = smartmoney.compute_signals(fields, oi)
        cmp_res = backtest.compare_smart(res["feats"], res["total"], pts_hist, top_n, min_score)
        if cmp_res is None:
            st.warning("Not enough smart-money history could be downloaded to compare (NSE may be blocking this server).")
        else:
            st.caption(f"Test window: {cmp_res['days']} sessions ({cmp_res['start']} to {cmp_res['end']}).")
            rows = []
            for lab, stt in [("Technical only", cmp_res["base"]), ("Technical + smart money", cmp_res["smart"])]:
                rows.append({"Version": lab, "Trades": stt.get("trades", 0),
                             "Win rate": f"{stt.get('win_rate', float('nan')):.0%}" if stt.get("trades") else "-",
                             "Expectancy (R)": round(stt.get("expectancy_r", float("nan")), 2) if stt.get("trades") else None,
                             "Total R": round(stt.get("total_r", 0), 1),
                             "Profit factor": round(stt.get("profit_factor", float("nan")), 2) if stt.get("trades") else None,
                             "Max drawdown (R)": round(stt.get("max_drawdown_r", float("nan")), 1) if stt.get("trades") else None})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            b, sm_ = cmp_res["base"], cmp_res["smart"]
            if b.get("trades") and sm_.get("trades"):
                better = sm_["expectancy_r"] - b["expectancy_r"]
                st.info(f"Smart money changed expectancy by **{better:+.2f} R per trade**. "
                        + ("Positive: keep it on. " if better > 0.05 else "Negative: consider switching it off. "
                           if better < -0.05 else "Roughly neutral. ")
                        + "Small samples are noisy, so re-check over longer windows.")

# ------------------------------------------------------------------ TAB 7: how it works
with T['help']:
    st.markdown(open(config.ROOT / "METHOD.md", encoding="utf-8").read())
