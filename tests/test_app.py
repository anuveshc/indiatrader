import os, sys
os.environ["TRADER_DEMO"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from streamlit.testing.v1 import AppTest

at = AppTest.from_file("../app.py", default_timeout=180)
at.run()
assert not at.exception, at.exception
print("tabs:", [t.label for t in at.tabs])
print("metrics:", [(m.label, m.value) for m in at.metric])
print("dataframes:", len(at.dataframe), "expanders:", len(at.expander))
# click 'add to tracker' and backtest buttons
for b in at.button:
    if "Add all picks" in b.label:
        b.click(); at.run(); assert not at.exception, at.exception
for b in at.button:
    if "Run backtest" in b.label:
        b.click(); at.run(); assert not at.exception, at.exception
print("metrics after backtest:", [(m.label, m.value) for m in at.metric][-6:])
print("success msgs:", [s.value for s in at.success])
print("warnings:", [w.value[:80] for w in at.warning][:5])
# switch chart stock
sb = [s for s in at.selectbox if s.label == "Stock"][0]
sb.select(sb.options[5]); at.run(); assert not at.exception, at.exception
# rerun to exercise tracker live status with saved trades
at.run(); assert not at.exception, at.exception
print("OK")
