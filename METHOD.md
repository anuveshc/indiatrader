## How the app picks stocks

**1. Universe - the "top 100".** By default this is the **NIFTY 100**: the 100 biggest NSE companies by free-float market cap, downloaded live from NSE. All of them also trade on BSE, so switching to BSE uses the same companies with BSE prices. You can also choose the *100 most-traded stocks in the NIFTY 500* or type in your own list.

**2. Score (0-100) for every stock, recalculated daily**

| Component | Max | What it rewards |
|---|---|---|
| Trend | 25 | Price above the 20/50/200-day EMAs, EMAs stacked 20 > 50 > 200, EMA20 rising |
| Momentum | 20 | RSI 55-70 (strong, not overbought), MACD histogram positive and rising |
| Relative strength | 20 | 20- and 60-day return vs NIFTY/SENSEX, ranked against the other 99 stocks |
| Breakout | 15 | Close above the prior 20-day high; within 3% of the 52-week high |
| Volume | 10 | 5-day volume vs 50-day average (accumulation) |
| Trend strength | 10 | ADX > 25 with +DI above -DI |
| Penalties | -20 | More than 2.5 ATR above EMA20 (chasing), ATR > 6% (too wild), RSI > 78 |
| News | ±5 | Recency-weighted headline sentiment (Google News, last 7 days) |
| Events | -5 | Results / board meeting within ~3 days (gap risk) |

**3. Top 10.** Highest scores that pass the filters: score ≥ minimum, 20-day average traded value ≥ ₹10 crore, ATR ≤ 6%, and **at most 3 per sector** so you are not loaded up on one theme.

**4. Market regime.** If the index is below its 50- and 200-day averages and fewer than 40% of stocks are above their 50-DMA, the app flags a **bearish** regime. Long breakouts fail much more often then. Cut your position sizes or sit out.

## The trade plan (swing trades, 2-10 days)

* **Entry trigger** = yesterday's high + 0.1%. Buy only if price trades *above* it, which confirms buyers are in control.
* **Entry zone**: don't chase more than 0.5 × ATR above the trigger. If it gaps beyond that, skip the trade.
* **Stop loss** = trigger − 1.5 × ATR(14), or just under the 5-day swing low if that is tighter but still sensible.
* **Targets**: T1 = 1.5R, T2 = 3R (R = entry − stop).
* **Management**: sell half at T1 and move the stop to your entry price. Trail the rest under the 20-EMA or exit at T2.
* **Time stop**: exit after 10 sessions if neither the stop nor T2 has been hit.
* **Position size** = (capital × risk %) ÷ (entry − stop), capped so that you never use leverage.

## When to enter and exit (time of day)

NSE/BSE timings: pre-open 09:00-09:15, continuous trading **09:15-15:30 IST** (07:45-14:00 Dubai time).

For each pick, the app downloads the last ~60 sessions of 15-minute bars and measures:

* **In which 15-minute slot the stock usually makes its day's low.** That's the historically best buy window (the first bar is ignored because opening lows are often unfillable).
* **In which slot it usually makes its day's high.** That's the best window to book profits.
* **Opening-range breakout (ORB) success**: on days price broke the first-30-minute high, how often it closed above that level.

General rules the app follows:

* Avoid 09:15-09:30. The opening auction spills over into wide, erratic swings.
* Best entries are usually **09:45-11:00** (trend for the day established) or **15:00-15:25** (confirmed close above the trigger for swing trades).
* 12:30-13:30 is often a low-volume lull, which gives poor breakouts.
* Intraday positions should be **flat by 15:10**, before brokers auto-square-off (≈15:15-15:25).

## Honest limitations

* This is a rules-based screener, **not investment advice**, and past patterns don't guarantee future results. Use the Backtest and "past recommendations" panels to see how it actually performs before risking money.
* Yahoo prices are delayed by ~15 minutes. For live execution, use your broker's terminal (Zerodha Kite, Upstox, ICICI Direct…).
* The sentiment score uses keywords, so it can misread sarcasm or complex headlines. Always read the headline itself.
* NSE's website sometimes blocks automated requests or non-Indian IP addresses. When that happens, the app falls back to Yahoo's earnings/dividend calendar.
* The backtest ignores taxes (STCG) and uses today's index members (survivorship bias), so treat its results as optimistic.

## Sector analysis (🏭 Sectors tab)

The tab tracks NSE's sectoral indices: NIFTY Bank, Private Bank, PSU Bank, Financial Services, IT, Auto, Pharma, Healthcare, FMCG, Metal, Realty, Energy, Oil & Gas, Media, Consumer Durables, Infra, Consumption, Commodities, PSE, Services and MNC.

* **Returns** over 1 day, 1 week, 1 month, 3 months, 6 months and 1 year. In the heatmap, each column is coloured on its own scale, so you can compare sectors within a period.
* **vs NIFTY 3M**: the sector's 3-month return minus NIFTY 50's.
* **Sector score (0-100)**: the same trend / momentum / breakout / ADX rules used for stocks, plus relative strength ranked across sectors.
* **Rotation (Relative Rotation Graph)**:
  * The x-axis is relative strength vs NIFTY, where 100 means moving in line with it.
  * The y-axis is the momentum of that relative strength.
  * Sectors usually rotate clockwise: 🔵 Improving → 🟢 Leading → 🟡 Weakening → 🔴 Lagging.
  * Long trades in Leading or Improving sectors have the wind behind them. Picks in Lagging sectors deserve extra caution.
* **Breadth inside your top 100**: how many of the sector's stocks are in your universe, the share above their 50-DMA, their average score, and how many made today's picks.
* **Adv/Dec and P/E** come from NSE's live feed. NSE blocks cloud servers, so these columns appear only when you run the app on your own computer.
* Every stock is mapped to its nearest sectoral index using NSE's industry classification. The **Sector trend** column in Top picks and All 100 stocks shows that sector's rotation status.

## Smart money (🏦 Smart money tab)

Prices move when big institutions buy or sell. This tab tracks their footprints using NSE's free daily files.

**Per stock (adds −14 to +14 points to the score when the sidebar switch is on):**

* **Delivery (−6 to +8).** Delivered shares are those actually taken into demat accounts, as opposed to intraday churn. The app compares the last 3 days with the prior 20-day average.
  * Price up with delivery 1.5x normal or more: +8. At 1.2x or more: +5. Above normal: +2.
  * Price down with heavy delivery means distribution: −3 to −6.
* **Futures open interest over 3 sessions (−6 to +6):**
  * Long build-up (price ↑, OI ↑): +6
  * Short covering (price ↑, OI ↓): +3
  * Long unwinding (price ↓, OI ↓): −3
  * Short build-up (price ↓, OI ↑): −6
  * Stocks without F&O contracts get 0.

**Market-wide (sets the position-size suggestion; does not change stock scores):**

* **FII index-futures positioning**: the % of FII index-futures contracts that are long, from NSE's participant-wise open interest file.
  * The app judges it against its own last 60 sessions, not fixed levels, because FIIs can stay net short for very long stretches.
  * Very low readings can also come before sharp short-covering rallies.
* **FII / DII net cash buying**: NSE's daily provisional figures. Each day's number is saved to your storage (Google Sheet or CSV), so the history builds up over time.

**Is it working?** In the Backtest tab, **Compare with vs without smart money** runs the same backtest twice over the same days, and shows whether the smart-money points improved the expectancy per trade.

**Data access.** The stock-level files come from NSE's archive server (nsearchives.nseindia.com). NSE's live FII/DII feed blocks most cloud servers. The **Data sources** table at the bottom of the tab shows what loaded. If something can't be reached, the app carries on without it.

## AI scoring engine (🤖 AI model tab)

You choose the engine in the sidebar: **Classic rules**, **AI model**, or **Blend** (the average of the two). News, events and smart-money points are added on top of whichever you pick.

**What the model sees.** About 45 measurements per stock per day:
* returns over 1 day to 1 year, and distance from the 52-week high and low
* distance from the 20/50/200-day EMAs, EMA slope, RSI(14) and RSI(2), MACD, ADX and directional spread
* Bollinger position and width, ATR %, realised volatility and volatility expansion
* volume surges, opening gap, where the stock closed within the day's range, and up-days out of the last 10
* strength vs the index (1 and 3 months) and vs sector peers, and liquidity rank
* market regime: index trend, volatility and breadth
* daily ranks of the key measures, so the model compares stocks with each other and not only against fixed levels

**What it learns.** For every past stock-day, the app simulates **its own swing trade plan**: buy above the trigger, ATR stop, half off at T1, rest at T2, 10-day time stop, costs included. The result in R is the target. Two gradient-boosted tree models learn to predict **expected R** and **win probability**.

**How it's tested (walk-forward).** Train on the past, predict the next quarter, retrain, repeat, over about the last 2 years.
* Training data always stops 11 sessions before each test block, because each outcome needs those days to play out. This prevents future prices leaking into training.
* The classic rules and the Blend are tested on the same days with the same simulator.
* The **decile chart** shows whether higher predictions really led to better trades.

**Leakage check.** During development, the same pipeline was run on pure random-walk prices. It correctly found no edge (IC 0.012 ± 0.010; flat deciles).

**Live use.** When AI or Blend is selected, the model is retrained on all available history (minus the last 11 sessions, whose outcomes aren't known yet). It's cached for the day, and the first run takes about a minute. Each pick shows the model's expected R, win %, and its three strongest drivers.

**Limits.** Markets change, so re-run the validation monthly and switch engines if the AI's edge fades. The test uses today's index members (survivorship bias applies to all engines equally). The model learns only from prices and volumes, because those are the only data with years of free history.
