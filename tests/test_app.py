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
# sectors tab drill-down
sp = [s for s in at.selectbox if s.label == "Sector"][0]
for opt in sp.options[:3] + sp.options[-2:]:
    sp.select(opt); at.run(); assert not at.exception, at.exception
print("sector options:", len(sp.options), "| tabs:", [t.label for t in at.tabs])
print("SECTORS OK")
# smart money tab
r = [x for x in at.radio if x.label == "Show"][0]
for opt in r.options:
    r.set_value(opt); at.run(); assert not at.exception, at.exception
for b in at.button:
    if "Compare with vs without" in b.label:
        b.click(); at.run(); assert not at.exception, at.exception
print("compare tables:", [d.value.shape for d in at.dataframe if "Version" in d.value.columns])
print("infos:", [i.value[:90] for i in at.info if "Smart money changed" in i.value])
# toggle smart off
t = [x for x in at.toggle if x.label.startswith("Add smart-money")][0]
t.set_value(False)
[b for b in at.button if "Run / refresh" in b.label][0].click(); at.run(); assert not at.exception, at.exception
print("SMART OK")
for b in at.button:
    if "Reset chart" in b.label:
        b.click(); at.run(); assert not at.exception, at.exception
print("RESET OK")
# AI engine
eng = [x for x in at.selectbox if x.label == "Scoring engine"][0]
for choice in ["AI model", "Blend"]:
    eng.select(choice)
    [b for b in at.button if "Run / refresh" in b.label][0].click(); at.run(timeout=600)
    assert not at.exception, at.exception
    print(choice, "caption:", [c.value for c in at.caption if c.value.startswith("Ranked by")][:1])
for b in at.button:
    if "walk-forward validation" in b.label:
        b.click(); at.run(timeout=900); assert not at.exception, at.exception
print("validation table:", [d.value.to_dict("records") for d in at.dataframe if "Engine" in d.value.columns][:1])
print("AI OK")
