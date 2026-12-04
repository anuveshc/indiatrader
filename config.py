"""Central settings. Edit these to change how the screener behaves."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / ".cache"
REPORT_DIR = ROOT / "reports"
for _d in (DATA_DIR, CACHE_DIR, REPORT_DIR):
    _d.mkdir(exist_ok=True)

TRADES_FILE = DATA_DIR / "trades.csv"
PICKS_HISTORY_FILE = DATA_DIR / "picks_history.csv"

# Yahoo Finance suffixes for Indian exchanges
EXCHANGE_SUFFIX = {"NSE": ".NS", "BSE": ".BO"}
BENCHMARK = {"NSE": "^NSEI", "BSE": "^BSESN"}          # NIFTY 50 / SENSEX
BENCHMARK_NAME = {"NSE": "NIFTY 50", "BSE": "SENSEX"}

# Market session (IST)
MARKET_OPEN = "09:15"
MARKET_CLOSE = "15:30"
INTRADAY_SQUARE_OFF = "15:10"   # leave room before broker auto square-off (~15:15-15:25)

# Trade-plan parameters
ATR_STOP_MULT = 1.5        # initial stop = entry - 1.5 x ATR(14)
T1_R = 1.5                 # first target at 1.5R
T2_R = 3.0                 # second target at 3R
MAX_HOLD_DAYS = 10         # time stop for swing trades
ENTRY_BUFFER_PCT = 0.001   # trigger = prior high + 0.1%
MAX_CHASE_ATR = 0.5        # don't buy more than 0.5 ATR above the trigger

# Filters
MIN_TRADED_VALUE_CR = 10   # min 20-day avg traded value (Rs crore)
MAX_ATR_PCT = 0.06         # skip names moving > 6% a day on average
DEFAULT_MIN_SCORE = 55

# Costs used in the backtest (round trip, approx brokerage + STT + charges)
ROUND_TRIP_COST_PCT = 0.0015

CACHE_TTL_MIN = 30         # minutes before price data is re-downloaded
