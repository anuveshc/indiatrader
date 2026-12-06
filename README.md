# India Trader 📈

A personal trading dashboard for the Indian markets (NSE / BSE). It covers:

* the **top 100 stocks** (NIFTY 100 by default, or the 100 most-traded in the NIFTY 500, or your own list)
* **charts** for each stock: daily candles with 20/50/200 EMAs, volume and RSI, plus 15-minute intraday candles with VWAP and the opening range
* **news** for each stock (Google News, scored positive/negative) and market headlines
* **corporate actions & board meetings** (dividends, bonus, splits, buybacks, results) from NSE filings
* the **daily top 10**, each with a full trade plan: buy-above trigger, entry zone, stop loss, two targets, quantity for your capital and risk
* the **best entry and exit time of day** for each pick, based on when that stock has actually made its daily low and high over the last ~60 sessions
* a **sector analysis** tab built on NSE's sectoral indices (returns, rotation, breadth)
* a **smart money** tab: delivery %, futures open-interest build-up, FII positioning and FII/DII flows. These can feed into the score, and the backtest can compare the score with and without them
* an **AI scoring engine**: a gradient-boosted model trained on 5 years of this app's own trade outcomes, validated walk-forward against the classic rules (choose Classic / AI / Blend in the sidebar)
* a **trade tracker** for the trades you take, a log of **how past picks performed**, and a **backtest**

## Run it online (phone + laptop, nothing to install)

Follow **SETUP_ONLINE.md**: Google Sheet for your trade log, then GitHub, then Streamlit Community Cloud. About 15 minutes, once.

## Run it on your own computer (first time takes ~2 minutes to install)

You need **Python 3.10+** (python.org).

**Windows:** unzip, then double-click `start.bat`
**Mac / Linux:** unzip, open Terminal in the folder, then run `bash start.sh`

The app opens in your browser at http://localhost:8501. The first analysis downloads 2 years of prices for 100 stocks and takes about 1-2 minutes. After that, results are cached for 30 minutes.

To try it without internet: `TRADER_DEMO=1 streamlit run app.py` (synthetic prices).

## Daily routine (Dubai time = IST − 1:30)

| When (Dubai) | When (IST) | What |
|---|---|---|
| after 14:00 | after 15:30 | Market closed. Click **Run / refresh** to get tomorrow's top 10 (or let the scheduled report do it) |
| evening | evening | Read the "why" and the upcoming events. Drop names with results tomorrow |
| 07:45-08:00 | 09:15-09:30 | Don't trade the first 15 minutes |
| 08:15-09:30 | 09:45-11:00 | Buy only if price trades **above the trigger and within the zone** |
| during the day | | Trade tracker → "action" column tells you if a stop or target was hit |
| by 13:40 | by 15:10 | Intraday trades: be flat. Swing trades: follow the T1/T2/stop plan |

## Automatic daily report

`python daily_report.py --exchange NSE --capital 500000 --risk 1` writes `reports/top_picks_NSE_<date>.html` and a `.csv`.

* **Mac/Linux (cron, 14:30 Dubai, Mon-Fri):** `30 14 * * 1-5 cd /path/to/india_trader && .venv/bin/python daily_report.py`
* **Windows:** Task Scheduler → Create Basic Task → Daily, weekdays 14:30 → Program: `run_daily_report.bat`

## Files

```
app.py               the dashboard (Streamlit)
daily_report.py      headless daily run -> HTML/CSV report
METHOD.md            full explanation of the scoring, trade plan and timing rules
trader/config.py     all tunable settings (stop multiple, targets, filters, costs)
trader/universe.py   top-100 list (live from NSE, with built-in fallback)
trader/data.py       Yahoo Finance prices (daily + intraday), caching, demo data
trader/news.py       Google News + sentiment
trader/corporate.py  NSE corporate actions / board meetings (+ Yahoo fallback)
trader/indicators.py EMA, RSI, MACD, ATR, ADX, Bollinger, VWAP
trader/scoring.py    score, top-10 selection, trade plans, market regime
trader/timing.py     best entry/exit time-of-day analysis
trader/backtest.py   walk-forward backtest
trader/tracker.py    your trades + history of picks
data/                trades.csv and picks_history.csv (created automatically)
```

## Good to know

* **Not investment advice.** This is a rules-based screener. Signals can and do lose money. Paper-trade for a few weeks and check the "past recommendations" panel before using real money.
* Prices come from Yahoo Finance and are delayed by about 15 minutes. Place orders through your broker's terminal.
* If NSE blocks the corporate-actions request (it sometimes does), the app falls back to Yahoo's earnings and dividend calendar.
* **Ideas to extend it:** connect a broker API (Zerodha Kite Connect / Upstox / Angel SmartAPI) for live prices and order placement, add Telegram or email alerts, or add a short-selling list for intraday.
