"""The 'top 100' universe.

Default: the NIFTY 100 (the 100 largest NSE companies by free-float market cap),
downloaded live from NSE / niftyindices. Every NIFTY 100 company is also listed on BSE,
so the same list is used when you switch the exchange to BSE (Yahoo suffix .BO).

Alternative: 'Most liquid 100' - the 100 stocks from the NIFTY 500 with the highest
20-day average traded value.
"""
from __future__ import annotations

import io
import logging

import pandas as pd
import requests

log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/csv,application/json,text/html,*/*",
}

INDEX_CSV_URLS = {
    "NIFTY 100": [
        "https://archives.nseindia.com/content/indices/ind_nifty100list.csv",
        "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
    ],
    "NIFTY 200": [
        "https://archives.nseindia.com/content/indices/ind_nifty200list.csv",
        "https://www.niftyindices.com/IndexConstituent/ind_nifty200list.csv",
    ],
    "NIFTY 500": [
        "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
        "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
    ],
}

# Fallback if the live list can't be downloaded. Best-effort snapshot; index
# membership changes twice a year, so the live download is always preferred.
FALLBACK_NIFTY100 = [
    ("ADANIENT", "Adani Enterprises", "Metals & Mining"), ("ADANIPORTS", "Adani Ports & SEZ", "Services"),
    ("APOLLOHOSP", "Apollo Hospitals", "Healthcare"), ("ASIANPAINT", "Asian Paints", "Consumer Durables"),
    ("AXISBANK", "Axis Bank", "Financial Services"), ("BAJAJ-AUTO", "Bajaj Auto", "Automobile"),
    ("BAJFINANCE", "Bajaj Finance", "Financial Services"), ("BAJAJFINSV", "Bajaj Finserv", "Financial Services"),
    ("BEL", "Bharat Electronics", "Capital Goods"), ("BHARTIARTL", "Bharti Airtel", "Telecommunication"),
    ("CIPLA", "Cipla", "Healthcare"), ("COALINDIA", "Coal India", "Oil Gas & Fuels"),
    ("DRREDDY", "Dr. Reddy's Laboratories", "Healthcare"), ("EICHERMOT", "Eicher Motors", "Automobile"),
    ("ETERNAL", "Eternal (Zomato)", "Consumer Services"), ("GRASIM", "Grasim Industries", "Construction Materials"),
    ("HCLTECH", "HCL Technologies", "Information Technology"), ("HDFCBANK", "HDFC Bank", "Financial Services"),
    ("HDFCLIFE", "HDFC Life Insurance", "Financial Services"), ("HEROMOTOCO", "Hero MotoCorp", "Automobile"),
    ("HINDALCO", "Hindalco Industries", "Metals & Mining"), ("HINDUNILVR", "Hindustan Unilever", "FMCG"),
    ("ICICIBANK", "ICICI Bank", "Financial Services"), ("INDUSINDBK", "IndusInd Bank", "Financial Services"),
    ("INDIGO", "InterGlobe Aviation", "Services"), ("INFY", "Infosys", "Information Technology"),
    ("ITC", "ITC", "FMCG"), ("JIOFIN", "Jio Financial Services", "Financial Services"),
    ("JSWSTEEL", "JSW Steel", "Metals & Mining"), ("KOTAKBANK", "Kotak Mahindra Bank", "Financial Services"),
    ("LT", "Larsen & Toubro", "Construction"), ("M&M", "Mahindra & Mahindra", "Automobile"),
    ("MARUTI", "Maruti Suzuki", "Automobile"), ("MAXHEALTH", "Max Healthcare", "Healthcare"),
    ("NESTLEIND", "Nestle India", "FMCG"), ("NTPC", "NTPC", "Power"), ("ONGC", "ONGC", "Oil Gas & Fuels"),
    ("POWERGRID", "Power Grid Corp", "Power"), ("RELIANCE", "Reliance Industries", "Oil Gas & Fuels"),
    ("SBILIFE", "SBI Life Insurance", "Financial Services"), ("SBIN", "State Bank of India", "Financial Services"),
    ("SHRIRAMFIN", "Shriram Finance", "Financial Services"), ("SUNPHARMA", "Sun Pharma", "Healthcare"),
    ("TATACONSUM", "Tata Consumer Products", "FMCG"), ("TMPV", "Tata Motors Passenger Vehicles", "Automobile"),
    ("TATASTEEL", "Tata Steel", "Metals & Mining"), ("TCS", "Tata Consultancy Services", "Information Technology"),
    ("TECHM", "Tech Mahindra", "Information Technology"), ("TITAN", "Titan Company", "Consumer Durables"),
    ("TRENT", "Trent", "Consumer Services"), ("ULTRACEMCO", "UltraTech Cement", "Construction Materials"),
    ("WIPRO", "Wipro", "Information Technology"),
    ("ABB", "ABB India", "Capital Goods"), ("ADANIENSOL", "Adani Energy Solutions", "Power"),
    ("ADANIGREEN", "Adani Green Energy", "Power"), ("ADANIPOWER", "Adani Power", "Power"),
    ("AMBUJACEM", "Ambuja Cements", "Construction Materials"), ("BAJAJHLDNG", "Bajaj Holdings", "Financial Services"),
    ("BANKBARODA", "Bank of Baroda", "Financial Services"), ("BPCL", "Bharat Petroleum", "Oil Gas & Fuels"),
    ("BOSCHLTD", "Bosch", "Automobile"), ("BRITANNIA", "Britannia Industries", "FMCG"),
    ("CANBK", "Canara Bank", "Financial Services"), ("CGPOWER", "CG Power", "Capital Goods"),
    ("CHOLAFIN", "Cholamandalam Investment", "Financial Services"), ("DABUR", "Dabur India", "FMCG"),
    ("DIVISLAB", "Divi's Laboratories", "Healthcare"), ("DLF", "DLF", "Realty"),
    ("DMART", "Avenue Supermarts", "Consumer Services"), ("GAIL", "GAIL (India)", "Oil Gas & Fuels"),
    ("GODREJCP", "Godrej Consumer Products", "FMCG"), ("HAL", "Hindustan Aeronautics", "Capital Goods"),
    ("HAVELLS", "Havells India", "Consumer Durables"), ("HINDZINC", "Hindustan Zinc", "Metals & Mining"),
    ("HYUNDAI", "Hyundai Motor India", "Automobile"), ("ICICIGI", "ICICI Lombard", "Financial Services"),
    ("ICICIPRULI", "ICICI Prudential Life", "Financial Services"), ("INDHOTEL", "Indian Hotels", "Consumer Services"),
    ("IOC", "Indian Oil Corp", "Oil Gas & Fuels"), ("IRFC", "Indian Railway Finance", "Financial Services"),
    ("JINDALSTEL", "Jindal Steel & Power", "Metals & Mining"), ("JSWENERGY", "JSW Energy", "Power"),
    ("LICI", "Life Insurance Corp", "Financial Services"), ("LODHA", "Lodha Developers", "Realty"),
    ("LTIM", "LTIMindtree", "Information Technology"), ("MAZDOCK", "Mazagon Dock", "Capital Goods"),
    ("NAUKRI", "Info Edge", "Consumer Services"), ("PFC", "Power Finance Corp", "Financial Services"),
    ("PIDILITIND", "Pidilite Industries", "Chemicals"), ("PNB", "Punjab National Bank", "Financial Services"),
    ("RECLTD", "REC", "Financial Services"), ("SHREECEM", "Shree Cement", "Construction Materials"),
    ("SIEMENS", "Siemens", "Capital Goods"), ("SOLARINDS", "Solar Industries", "Chemicals"),
    ("SWIGGY", "Swiggy", "Consumer Services"), ("TATAPOWER", "Tata Power", "Power"),
    ("TORNTPHARM", "Torrent Pharma", "Healthcare"), ("TVSMOTOR", "TVS Motor", "Automobile"),
    ("UNITDSPR", "United Spirits", "FMCG"), ("VBL", "Varun Beverages", "FMCG"),
    ("VEDL", "Vedanta", "Metals & Mining"), ("ZYDUSLIFE", "Zydus Lifesciences", "Healthcare"),
]


def _download_index_csv(index_name: str) -> pd.DataFrame | None:
    for url in INDEX_CSV_URLS.get(index_name, []):
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
            df.columns = [c.strip() for c in df.columns]
            if "Symbol" in df.columns:
                out = pd.DataFrame({
                    "symbol": df["Symbol"].str.strip(),
                    "company": df.get("Company Name", df["Symbol"]).astype(str).str.strip(),
                    "sector": df.get("Industry", pd.Series(["-"] * len(df))).astype(str).str.strip(),
                })
                return out
        except Exception as e:  # network / format issues -> try next URL
            log.warning("Index download failed %s: %s", url, e)
    return None


def get_universe(index_name: str = "NIFTY 100") -> tuple[pd.DataFrame, str]:
    """Returns (DataFrame[symbol, company, sector], source_description)."""
    df = _download_index_csv(index_name)
    if df is not None and len(df) > 0:
        return df, f"{index_name} - live list from NSE ({len(df)} stocks)"
    if index_name == "NIFTY 100":
        fb = pd.DataFrame(FALLBACK_NIFTY100, columns=["symbol", "company", "sector"])
        return fb, f"NIFTY 100 - built-in snapshot ({len(fb)} stocks; live list unavailable)"
    # For larger indices fall back to NIFTY 100
    return get_universe("NIFTY 100")


def parse_custom(text: str) -> pd.DataFrame:
    syms = [s.strip().upper() for s in text.replace("\n", ",").split(",") if s.strip()]
    return pd.DataFrame({"symbol": syms, "company": syms, "sector": "-"})
