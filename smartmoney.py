"""'Smart money' - what institutions are doing, from NSE's free daily files.

Per stock (daily):
  * Delivery volume  - shares actually taken into demat vs intraday churn (sec_bhavdata_full file).
                       Rising delivery on up-days = genuine accumulation.
  * Futures open interest build-up - price vs OI change over 3 sessions:
        price up + OI up   = long build-up   (new buyers, bullish)
        price up + OI down = short covering   (mildly bullish)
        price down + OI down = long unwinding (mildly bearish)
        price down + OI up = short build-up   (new sellers, bearish)
Market-wide:
  * FII index-futures positioning (participant-wise OI file): % of FII index-futures contracts that are long,
    judged against its own recent range.
  * FII / DII net cash buying (NSE daily provisional figures), stored day by day to build a history.

Files come from NSE's archive servers. Past days never change, so they are cached permanently.
"""
from __future__ import annotations

import io
import logging
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

from . import config
from .data import IST, _cache_get, _cache_put, _seed, demo_mode, synthetic_daily

log = logging.getLogger(__name__)

HOSTS = ["https://nsearchives.nseindia.com", "https://archives.nseindia.com"]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Referer": "https://www.nseindia.com/",
}
FOREVER_MIN = 60 * 24 * 3650
MISSING = "MISSING"

# Points
DELIV_PTS = {"strong_acc": 8, "acc": 5, "mild_acc": 2, "strong_dist": -6, "dist": -3}
OI_PTS = {"Long build-up": 6, "Short covering": 3, "Long unwinding": -3, "Short build-up": -6}
SMART_MAX = 14

_status: dict[str, str] = {}      # data-source -> human readable status (shown in the app)


def status() -> dict[str, str]:
    return dict(_status)


# ------------------------------------------------------------------ download helpers
_session: requests.Session | None = None
_cookie_failed = False
REFUSED = "REFUSED"


def _cookie_session() -> requests.Session | None:
    global _session, _cookie_failed
    if _session is None and not _cookie_failed:
        try:
            s = requests.Session()
            s.headers.update(HEADERS)
            s.get("https://www.nseindia.com", timeout=10)
            _session = s
        except Exception:
            _cookie_failed = True      # don't keep retrying within this run
            return None
    return _session


def _get(path: str) -> bytes | None:
    """Try each archive host; then retry with NSE cookies if refused.
    Returns None if the file doesn't exist (e.g. a holiday); raises ConnectionError if NSE refused us,
    so that a temporary block is not remembered as 'no file'."""
    refused, not_found = False, False
    for host in HOSTS:
        try:
            r = requests.get(host + path, headers=HEADERS, timeout=20)
            if r.status_code == 200 and r.content:
                return r.content
            if r.status_code == 404:
                not_found = True
            else:
                refused = True
        except Exception as e:
            log.debug("GET %s%s failed: %s", host, path, e)
            refused = True
    if refused:
        s = _cookie_session()
        if s is not None:
            for host in HOSTS:
                try:
                    r = s.get(host + path, timeout=20)
                    if r.status_code == 200 and r.content:
                        return r.content
                    if r.status_code == 404:
                        not_found = True
                except Exception:
                    pass
    if not_found:
        return None
    raise ConnectionError(f"NSE archive refused {path}")


def _unzip_first_csv(content: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return z.read(name)


def _candidate_dates(n_trading: int) -> list[pd.Timestamp]:
    """Weekdays going back far enough to contain n trading sessions (holidays are skipped later)."""
    now = pd.Timestamp.now(tz=IST)
    end = pd.Timestamp(now.date())
    days = pd.bdate_range(end=end, periods=int(n_trading * 1.45) + 8)
    return list(days[::-1])


def _cached_day(kind: str, d: pd.Timestamp, loader):
    key = f"smart|{kind}|{d:%Y%m%d}"
    hit = _cache_get(key, FOREVER_MIN)
    if hit is not None:
        if isinstance(hit, str) and hit == MISSING:
            # holidays: remember for a day; today's file: retry after 30 minutes
            age_ok = _cache_get(key, 30 if d.date() == pd.Timestamp.now(tz=IST).date() else 60 * 24)
            if age_ok is not None:
                return None
        else:
            return hit
    try:
        df = loader(d)
    except ConnectionError:
        return REFUSED                   # blocked / offline - try again next time, don't cache
    except Exception as e:
        log.debug("%s %s parse failed: %s", kind, d.date(), e)
        df = None
    _cache_put(key, df if df is not None else MISSING)
    return df


def _collect(kind: str, loader, n_days: int, progress=None) -> dict[pd.Timestamp, pd.DataFrame]:
    dates = _candidate_dates(n_days)
    out, refused = {}, 0
    # probe the most recent few days first; if NSE refuses all of them, stop instead of retrying for ages
    for d in dates[:3]:
        df = _cached_day(kind, d, loader)
        if isinstance(df, str) and df == REFUSED:
            refused += 1
        elif df is not None:
            out[d] = df
    if refused == 3:
        return {}
    rest = dates[3:]
    with ThreadPoolExecutor(max_workers=6) as ex:
        for i, (d, df) in enumerate(zip(rest, ex.map(lambda x: _cached_day(kind, x, loader), rest))):
            if progress:
                progress(i / max(1, len(rest)))
            if df is not None and not isinstance(df, str):
                out[d] = df
    keep = sorted(out)[-n_days:]
    return {d: out[d] for d in keep}


# ------------------------------------------------------------------ parsers
def _load_delivery(d: pd.Timestamp) -> pd.DataFrame | None:
    raw = _get(f"/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv")
    if raw is None:
        return None
    return parse_delivery(raw)


def parse_delivery(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), skipinitialspace=True)
    df.columns = [c.strip().upper() for c in df.columns]
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    df = df[df["SERIES"].isin(["EQ", "BE"])].copy()
    out = pd.DataFrame({
        "symbol": df["SYMBOL"].astype(str).str.strip(),
        "close": pd.to_numeric(df["CLOSE_PRICE"], errors="coerce"),
        "volume": pd.to_numeric(df["TTL_TRD_QNTY"], errors="coerce"),
        "deliv_qty": pd.to_numeric(df["DELIV_QTY"], errors="coerce"),
        "deliv_pct": pd.to_numeric(df["DELIV_PER"], errors="coerce"),
    })
    return out.dropna(subset=["close"]).drop_duplicates("symbol")


def _load_oi(d: pd.Timestamp) -> pd.DataFrame | None:
    try:
        raw = _get(f"/archives/nsccl/mwpl/combineoi_{d:%d%m%Y}.zip")
    except ConnectionError:
        raw = None
    if raw is not None:
        try:
            return parse_combined_oi(_unzip_first_csv(raw))
        except Exception as e:
            log.debug("combineoi parse failed: %s", e)
    raw = _get(f"/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip")
    if raw is not None:
        return parse_fo_bhavcopy(_unzip_first_csv(raw))
    return None


def parse_combined_oi(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), skipinitialspace=True)
    cols = {c.lower().strip(): c for c in df.columns}
    sym = next(cols[c] for c in cols if "symbol" in c)
    oi = next(cols[c] for c in cols if "open interest" in c)
    out = pd.DataFrame({"symbol": df[sym].astype(str).str.strip(), "oi": pd.to_numeric(df[oi], errors="coerce")})
    return out.dropna().groupby("symbol", as_index=False)["oi"].sum()


def parse_fo_bhavcopy(raw: bytes) -> pd.DataFrame:
    """NSE UDiFF F&O bhavcopy: total stock-futures open interest per symbol (all expiries)."""
    df = pd.read_csv(io.BytesIO(raw), low_memory=False)
    df = df[df["FinInstrmTp"].astype(str).str.strip() == "STF"]
    out = df.groupby(df["TckrSymb"].astype(str).str.strip())["OpnIntrst"].sum().reset_index()
    out.columns = ["symbol", "oi"]
    return out


def _load_participant(d: pd.Timestamp) -> pd.DataFrame | None:
    raw = _get(f"/content/nsccl/fao_participant_oi_{d:%d%m%Y}.csv")
    return parse_participant(raw) if raw is not None else None


def parse_participant(raw: bytes) -> pd.DataFrame:
    text = raw.decode("utf-8", errors="ignore").replace("\t", "")
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if "client type" in ln.lower())
    df = pd.read_csv(io.StringIO("\n".join(lines[start:])), skipinitialspace=True)
    df.columns = [c.strip() for c in df.columns]
    df["Client Type"] = df["Client Type"].astype(str).str.strip().str.upper()
    df = df.set_index("Client Type")
    return df.apply(pd.to_numeric, errors="coerce")


# ------------------------------------------------------------------ demo data
def _demo_panels(symbols: list[str], n_days: int):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n_days)
    deliv, oi = {}, {}
    for s in symbols:
        d = synthetic_daily(s).reindex(idx).ffill()
        rng = np.random.default_rng(_seed(s) + 11)
        pct = np.clip(45 + 15 * np.sign(d["close"].pct_change().fillna(0)) * rng.random(len(idx))
                      + rng.normal(0, 8, len(idx)), 10, 95)
        deliv[s] = pd.DataFrame({"close": d["close"], "volume": d["volume"], "deliv_pct": pct,
                                 "deliv_qty": d["volume"] * pct / 100}, index=idx)
        oi[s] = pd.Series(1e6 * np.exp(np.cumsum(rng.normal(0, 0.03, len(idx)))), index=idx)
    return deliv, oi


def _demo_participant(n_days: int) -> pd.DataFrame:
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n_days)
    rng = np.random.default_rng(3)
    longp = np.clip(20 + np.cumsum(rng.normal(0, 1.2, n_days)), 5, 80)
    return pd.DataFrame({"fii_long_pct": longp, "fii_net_index_fut": (longp - 50) * 4000,
                         "fii_stock_fut_long_pct": np.clip(longp + 30, 0, 100)}, index=idx)


# ------------------------------------------------------------------ public API
def load_panels(symbols: list[str], n_days: int = 30, progress=None):
    """Returns (delivery DataFrames per field [dates x symbols], OI DataFrame [dates x symbols])."""
    if demo_mode():
        deliv, oi = _demo_panels(symbols, n_days)
        fields = {f: pd.DataFrame({s: deliv[s][f] for s in symbols}) for f in
                  ["close", "volume", "deliv_qty", "deliv_pct"]}
        _status.update({"Delivery (NSE bhavcopy)": f"demo data, {n_days} days",
                        "Futures OI (NSE)": f"demo data, {n_days} days"})
        return fields, pd.DataFrame(oi)

    want = set(symbols)
    dd = _collect("deliv", _load_delivery, n_days, (lambda f: progress(0.6 * f)) if progress else None)
    od = _collect("oi", _load_oi, n_days, (lambda f: progress(0.6 + 0.4 * f)) if progress else None)
    fields = {}
    if dd:
        long = pd.concat([df[df["symbol"].isin(want)].assign(date=d) for d, df in dd.items()])
        for f in ["close", "volume", "deliv_qty", "deliv_pct"]:
            fields[f] = long.pivot_table(index="date", columns="symbol", values=f, aggfunc="last").sort_index()
        _status["Delivery (NSE bhavcopy)"] = f"✅ {len(dd)} sessions, latest {max(dd):%d %b}"
    else:
        _status["Delivery (NSE bhavcopy)"] = "❌ not reachable from this server"
    oi = pd.DataFrame()
    if od:
        long = pd.concat([df[df["symbol"].isin(want)].assign(date=d) for d, df in od.items()])
        oi = long.pivot_table(index="date", columns="symbol", values="oi", aggfunc="last").sort_index()
        _status["Futures OI (NSE)"] = f"✅ {len(od)} sessions, latest {max(od):%d %b}"
    else:
        _status["Futures OI (NSE)"] = "❌ not reachable from this server"
    return fields, oi


def compute_signals(fields: dict, oi: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (points [dates x symbols], latest per-symbol table)."""
    if not fields or "deliv_qty" not in fields or fields["deliv_qty"].empty:
        return pd.DataFrame(), pd.DataFrame()
    close, dq, dpct = fields["close"], fields["deliv_qty"], fields["deliv_pct"]
    pc3 = close.pct_change(3, fill_method=None)
    ratio = dq.rolling(3, min_periods=2).mean() / dq.shift(3).rolling(20, min_periods=8).mean()
    d_pts = pd.DataFrame(np.select(
        [(pc3 > 0) & (ratio >= 1.5), (pc3 > 0) & (ratio >= 1.2), (pc3 > 0) & (ratio >= 1.0),
         (pc3 < 0) & (ratio >= 1.5), (pc3 < 0) & (ratio >= 1.2)],
        [DELIV_PTS["strong_acc"], DELIV_PTS["acc"], DELIV_PTS["mild_acc"], DELIV_PTS["strong_dist"],
         DELIV_PTS["dist"]], 0), index=close.index, columns=close.columns)
    d_pts = d_pts.where(ratio.notna(), 0)

    o_pts = pd.DataFrame(0, index=close.index, columns=close.columns, dtype=float)
    o_lab = pd.DataFrame("-", index=close.index, columns=close.columns)
    oc3 = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    if oi is not None and not oi.empty:
        oi = oi.reindex(index=close.index, columns=close.columns)
        oc3 = oi.pct_change(3, fill_method=None)
        conds = {
            "Long build-up": (pc3 > 0.005) & (oc3 > 0.03),
            "Short covering": (pc3 > 0.005) & (oc3 < -0.03),
            "Long unwinding": (pc3 < -0.005) & (oc3 < -0.03),
            "Short build-up": (pc3 < -0.005) & (oc3 > 0.03),
        }
        for lab, cond in conds.items():
            cond = cond.fillna(False)
            o_pts = o_pts.mask(cond, OI_PTS[lab])
            o_lab = o_lab.mask(cond, lab)
        o_lab = o_lab.where(oi.notna(), "Not in F&O")

    pts = (d_pts + o_pts).clip(-SMART_MAX, SMART_MAX)
    last = close.index[-1]
    avg20 = dpct.shift(1).rolling(20, min_periods=8).mean()
    tbl = pd.DataFrame({
        "smart_money": pts.loc[last],
        "deliv_pct": dpct.loc[last].round(1),
        "deliv_pct_avg20": avg20.loc[last].round(1),
        "deliv_ratio": ratio.loc[last].round(2),
        "deliv_pts": d_pts.loc[last],
        "oi_chg_3d_%": (100 * oc3.loc[last]).round(1),
        "oi_signal": o_lab.loc[last],
        "oi_pts": o_pts.loc[last],
        "price_chg_3d_%": (100 * pc3.loc[last]).round(2),
    })
    tbl["smart_signal"] = tbl.apply(_signal_text, axis=1)
    tbl.attrs["as_of"] = last
    return pts, tbl


def _signal_text(r) -> str:
    bits = []
    if r["deliv_pts"] >= 5:
        bits.append(f"Accumulation: delivery {r['deliv_ratio']:.1f}x normal on rising price")
    elif r["deliv_pts"] > 0:
        bits.append("Delivery above normal on rising price")
    elif r["deliv_pts"] <= -3:
        bits.append(f"Distribution: delivery {r['deliv_ratio']:.1f}x normal on falling price")
    if r["oi_signal"] in OI_PTS:
        bits.append(f"{r['oi_signal']} (OI {r['oi_chg_3d_%']:+.1f}% in 3 days)")
    return "; ".join(bits) if bits else "No clear institutional footprint"


def load_participant_history(n_days: int = 60) -> pd.DataFrame:
    """Daily FII positioning: % of FII index-futures contracts that are long, and net contracts."""
    if demo_mode():
        _status["FII futures positioning (NSE)"] = "demo data"
        return _demo_participant(n_days)
    days = _collect("part", _load_participant, n_days)
    if not days:
        _status["FII futures positioning (NSE)"] = "❌ not reachable from this server"
        return pd.DataFrame()
    rows = {}
    for d, df in days.items():
        try:
            fii = df.loc["FII"]
            L, S = fii["Future Index Long"], fii["Future Index Short"]
            sl, ss = fii["Future Stock Long"], fii["Future Stock Short"]
            rows[d] = {"fii_long_pct": 100 * L / (L + S), "fii_net_index_fut": L - S,
                       "fii_stock_fut_long_pct": 100 * sl / (sl + ss)}
        except Exception:
            continue
    out = pd.DataFrame(rows).T.sort_index()
    _status["FII futures positioning (NSE)"] = f"✅ {len(out)} sessions, latest {out.index[-1]:%d %b}" \
        if len(out) else "❌ file format not recognised"
    return out


def fetch_fii_dii_today() -> dict | None:
    """Latest provisional FII/DII net cash buying (Rs crore). NSE's API - blocked on most cloud servers."""
    if demo_mode():
        rng = np.random.default_rng(int(pd.Timestamp.today().strftime("%Y%m%d")))
        _status["FII/DII cash flows (NSE)"] = "demo data"
        return {"date": pd.Timestamp.today().normalize(), "fii_net": round(rng.normal(-800, 1500), 2),
                "dii_net": round(rng.normal(1500, 1200), 2)}
    try:
        from .corporate import _nse_get, _nse_session
        js = _nse_get(_nse_session(), "/api/fiidiiTradeReact", {})
        out = {}
        for row in js:
            cat = str(row.get("category", "")).upper()
            net = pd.to_numeric(row.get("netValue"), errors="coerce")
            if "FII" in cat or "FPI" in cat:
                out["fii_net"] = float(net)
            elif "DII" in cat:
                out["dii_net"] = float(net)
            out["date"] = pd.to_datetime(row.get("date"), dayfirst=True, errors="coerce")
        if "fii_net" in out:
            _status["FII/DII cash flows (NSE)"] = f"✅ latest {out['date']:%d %b}"
            return out
    except Exception as e:
        log.warning("FII/DII API unavailable: %s", e)
    _status["FII/DII cash flows (NSE)"] = "❌ NSE live API blocked here - history shows days saved earlier"
    return None


def smart_regime(part: pd.DataFrame, flows: pd.DataFrame | None) -> dict:
    """Summarise institutional positioning into a label and a position-size suggestion."""
    out = {"label": "Unknown", "detail": [], "size": "Normal position size"}
    score = 0
    if part is not None and len(part) >= 5:
        lp = part["fii_long_pct"]
        pctile = 100 * (lp.rank(pct=True).iloc[-1])
        chg5 = lp.iloc[-1] - lp.iloc[-6] if len(lp) > 5 else 0
        out.update({"fii_long_pct": lp.iloc[-1], "fii_long_pctile": pctile, "fii_long_chg5": chg5})
        out["detail"].append(f"FIIs are {lp.iloc[-1]:.1f}% long in index futures "
                             f"({chg5:+.1f} pts in 5 sessions; {pctile:.0f}th percentile of the last {len(lp)} sessions)")
        score += (1 if chg5 > 1 else -1 if chg5 < -1 else 0) + (1 if pctile >= 70 else -1 if pctile <= 30 else 0)
        if pctile <= 10:
            out["detail"].append("Positioning is at an extreme short - these often precede sharp short-covering rallies, "
                                 "so don't short aggressively either")
    if flows is not None and len(flows) >= 1:
        f5 = flows.tail(5)
        fii5, dii5 = f5["fii_net"].sum(), f5["dii_net"].sum()
        out.update({"fii_5d": fii5, "dii_5d": dii5})
        out["detail"].append(f"Last {len(f5)} sessions: FII net ₹{fii5:,.0f} cr, DII net ₹{dii5:,.0f} cr")
        score += (1 if fii5 + dii5 > 0 else -1) + (1 if fii5 > 0 else 0)
    out["score"] = score
    if score >= 2:
        out["label"], out["size"] = "Supportive", "Normal position size"
    elif score <= -2:
        out["label"], out["size"] = "Cautious", "Consider half position size and tighter selection"
    elif out["detail"]:
        out["label"] = "Mixed"
    return out
