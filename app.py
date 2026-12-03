"""India Trader - NSE/BSE Top-100 screener, charts, news, corporate actions and daily top-10 trade plans.

Run:  streamlit run app.py
Demo without internet:  TRADER_DEMO=1 streamlit run app.py
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from trader import backtest, config, storage, tracker
from trader.storage import StorageError
from trader.data import demo_mode, fetch_intraday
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
    min_score = st.slider("Minimum score for a pick", 30, 90, config.DEFAULT_MIN_SCORE)
    top_n = st.slider("Number of picks", 5, 20, 10)
    with_news = st.toggle("Include news sentiment", True)
    with_events = st.toggle("Include corporate actions", True)
    with_timing = st.toggle("Intraday entry/exit timing", True)
    go_btn = st.button("🔄 Run / refresh analysis", type="primary", width="stretch")
    st.caption("Data: Yahoo Finance (≈15 min delayed), NSE filings, Google News. "
               "Market hours 09:15-15:30 IST (07:45-14:00 Dubai).")
    st.caption("⚠️ Educational screening tool, not investment advice. Rules-based signals can and do lose money. "
               "Paper-trade first and consider a SEBI-registered adviser.")


def _progress_cb(bar):
    def cb(msg, frac):
        bar.progress(min(1.0, frac), text=msg)
    return cb


if go_btn or "res" not in st.session_state:
    bar = st.progress(0.0, text="Starting…")
    st.session_state.res = run(exchange, universe_choice, custom, capital, risk_pct, min_score, top_n,
                               with_news, with_events, with_timing, progress=_progress_cb(bar))
    bar.empty()
    r0 = st.session_state.res
    if "picks" in r0 and not r0["picks"].empty:
        try:
            r0["picks_saved"] = tracker.save_picks(r0["picks"], exchange)
        except StorageError as e:
            r0["picks_saved"] = False
            st.warning(f"Today's picks were not saved: {e}")

res = st.session_state.res
if "error" in res:
    st.error(res["error"])
    st.stop()

ranked, picks, regime = res["ranked"], res["picks"], res["regime"]
as_of = ranked["as_of"].iloc[0]

# ------------------------------------------------------------------ header
c1, c2, c3, c4 = st.columns(4)
c1.metric(f"{config.BENCHMARK_NAME[res['exchange']]}", f"{regime.get('index_close', float('nan')):,.0f}",
          f"{100 * regime.get('index_chg', 0):+.2f}%")
c2.metric("Market regime", regime["label"])
c3.metric("Breadth (> 50-DMA)", f"{regime['breadth']:.0f}%")
c4.metric("Data as of", str(as_of))
st.caption(f"Universe: {res['universe_source']} · Corporate actions: {res['events_source']} · "
           f"Trades & picks saved to: {storage.label()}")
if regime["label"] == "Bearish":
    st.error("Market regime is bearish - long setups fail more often. Consider half position sizes or staying in cash.")
elif regime["label"] == "Choppy":
    st.info("Market is choppy - be selective, take partial profits early. " + regime.get("detail", ""))

tabs = st.tabs(["🏆 Top picks", "📊 All 100 stocks", "📈 Charts", "📰 News & corporate actions",
                "📒 Trade tracker", "🧪 Backtest", "ℹ️ How it works"])

# ------------------------------------------------------------------ TAB 1: top picks
with tabs[0]:
    st.subheader(f"Top {len(picks)} for the next session")
    if picks.empty:
        st.warning("No stock passed the minimum score and filters today. Lower the minimum score or stay in cash.")
    else:
        show = ["rank", "symbol", "company", "sector", "close", "score", "setup", "entry_trigger", "entry_zone",
                "stop", "t1", "t2", "qty", "risk_rs", "entry_window", "exit_window", "news_sentiment", "events"]
        show = [c for c in show if c in picks.columns]
        st.dataframe(
            picks[show], hide_index=True, width="stretch",
            column_config={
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
with tabs[1]:
    st.subheader("Full universe ranked by score")
    cols = ["symbol", "company", "sector", "close", "chg_%", "score", "trend", "momentum", "rel_strength",
            "breakout", "volume", "strength", "penalty", "rsi", "adx", "vol_ratio", "atr_%", "traded_value_cr",
            "setup", "events"]
    st.dataframe(ranked[cols], hide_index=True, width="stretch", height=600,
                 column_config={"score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100,
                                                                         format="%.0f"),
                                "traded_value_cr": st.column_config.NumberColumn("Avg value ₹cr", format="%.0f")})
    st.markdown("**Weakest 10 (avoid / exit longs)**")
    st.dataframe(ranked.tail(10)[["symbol", "company", "close", "chg_%", "score", "rsi", "trend"]][::-1],
                 hide_index=True, width="stretch")

# ------------------------------------------------------------------ TAB 3: charts
with tabs[2]:
    syms = list(ranked["symbol"])
    default = picks["symbol"].iloc[0] if not picks.empty else syms[0]
    sym = st.selectbox("Stock", syms, index=syms.index(default))
    f = res["feats"][sym].tail(250)
    row = ranked.set_index("symbol").loc[sym]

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
with tabs[3]:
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
        st.dataframe(live[["symbol", "status", "qty", "entry", "stop", "t1", "t2", "ltp", "pnl_rs", "pnl_%",
                           "action"]], hide_index=True, width="stretch")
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


with tabs[4]:
    render_tracker()

# ------------------------------------------------------------------ TAB 6: backtest
with tabs[5]:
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

# ------------------------------------------------------------------ TAB 7: how it works
with tabs[6]:
    st.markdown(open(config.ROOT / "METHOD.md", encoding="utf-8").read())
