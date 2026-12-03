"""Headless daily run: writes reports/top_picks_<date>.html and .csv and logs the picks.

Schedule it after the close (e.g. 16:00 IST = 14:30 Dubai) so the plan is ready for the next session:
  macOS/Linux cron:  30 14 * * 1-5  cd /path/to/india_trader && python3 daily_report.py
  Windows: Task Scheduler -> Daily, Mon-Fri -> run_daily_report.bat

Usage: python daily_report.py [--exchange NSE|BSE] [--capital 500000] [--risk 1.0] [--top 10]
"""
from __future__ import annotations

import argparse
import html

from trader import config, tracker
from trader.pipeline import run


def to_html(res: dict) -> str:
    p, reg = res["picks"], res["regime"]
    as_of = res["ranked"]["as_of"].iloc[0]
    rows = []
    for _, r in p.iterrows():
        why = "<br>".join(html.escape(w) for w in r["why"])
        rows.append(f"""<tr><td>{r['rank']}</td><td><b>{r['symbol']}</b><br><small>{html.escape(str(r['company']))}</small></td>
<td>{r['score']:.0f}</td><td>{r['setup']}</td><td>₹{r['entry_trigger']:,.2f}<br><small>{r['entry_zone']}</small></td>
<td>₹{r['stop']:,.2f}</td><td>₹{r['t1']:,.2f} / ₹{r['t2']:,.2f}</td><td>{r['qty']}</td>
<td>{r.get('entry_window', '-')}</td><td>{r.get('exit_window', '-')}</td>
<td><small>{why}</small></td><td><small>{html.escape(str(r.get('events', '')))}</small></td></tr>""")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Top picks {as_of}</title>
<style>body{{font-family:system-ui,Arial;margin:24px;color:#111}}table{{border-collapse:collapse;width:100%}}
th,td{{border-bottom:1px solid #e5e7eb;padding:8px;text-align:left;vertical-align:top;font-size:14px}}
th{{background:#f3f4f6}}.note{{color:#555;font-size:13px}}</style></head><body>
<h2>Top {len(p)} - {res['exchange']} - data as of {as_of}</h2>
<p><b>Market regime:</b> {reg['label']} - {html.escape(reg.get('detail', ''))}</p>
<table><tr><th>#</th><th>Stock</th><th>Score</th><th>Setup</th><th>Buy above</th><th>Stop</th><th>T1 / T2</th>
<th>Qty</th><th>Entry (IST)</th><th>Exit (IST)</th><th>Why</th><th>Events</th></tr>{''.join(rows)}</table>
<p class="note">Rules: skip 09:15-09:30; buy only above the trigger and within the zone; sell half at T1 and move the stop
to entry; exit the rest at T2 or after {config.MAX_HOLD_DAYS} sessions. Educational screening output, not investment advice.</p>
</body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exchange", default="NSE", choices=["NSE", "BSE"])
    ap.add_argument("--capital", type=float, default=500000)
    ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--min-score", type=float, default=config.DEFAULT_MIN_SCORE)
    a = ap.parse_args()
    res = run(a.exchange, capital=a.capital, risk_pct=a.risk, top_n=a.top, min_score=a.min_score,
              progress=lambda m, f: print(f"[{f:4.0%}] {m}"))
    if "error" in res:
        raise SystemExit(res["error"])
    p = res["picks"]
    as_of = res["ranked"]["as_of"].iloc[0]
    tracker.save_picks(p, a.exchange)
    csv_path = config.REPORT_DIR / f"top_picks_{a.exchange}_{as_of}.csv"
    html_path = config.REPORT_DIR / f"top_picks_{a.exchange}_{as_of}.html"
    p.drop(columns=["why"], errors="ignore").to_csv(csv_path, index=False)
    html_path.write_text(to_html(res), encoding="utf-8")
    print(f"\nMarket regime: {res['regime']['label']}")
    cols = ["rank", "symbol", "score", "setup", "entry_trigger", "stop", "t1", "t2", "qty", "entry_window", "exit_window"]
    print(p[[c for c in cols if c in p.columns]].to_string(index=False))
    print(f"\nSaved {html_path}\nSaved {csv_path}")


if __name__ == "__main__":
    main()
