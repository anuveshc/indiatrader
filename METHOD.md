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
