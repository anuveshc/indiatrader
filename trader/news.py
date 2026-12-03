"""Stock news from Google News RSS (India edition) with a simple finance-tuned sentiment score."""
from __future__ import annotations

import logging
import re
import urllib.parse
from datetime import datetime, timezone

import pandas as pd

from .data import demo_mode

log = logging.getLogger(__name__)

POSITIVE = [
    "surge", "surges", "jump", "jumps", "rally", "rallies", "gain", "gains", "beat", "beats", "record",
    "upgrade", "upgrades", "outperform", "buy rating", "target raised", "raises target", "order win",
    "bags order", "wins order", "secures", "approval", "approves", "expansion", "acquire", "acquisition",
    "bonus", "buyback", "strong", "growth", "profit rises", "profit jumps", "soar", "soars", "52-week high",
    "all-time high", "record high", "rises", "climbs", "higher", "robust", "upbeat", "dividend", "stake buy",
    "partnership", "launch", "inflows", "rerating",
]
NEGATIVE = [
    "fall", "falls", "drop", "drops", "plunge", "plunges", "slump", "slumps", "miss", "misses", "downgrade",
    "downgrades", "underperform", "sell rating", "target cut", "cuts target", "loss", "losses", "probe",
    "penalty", "fine", "fraud", "raid", "resigns", "resignation", "default", "weak", "cut", "lawsuit",
    "ban", "decline", "declines", "slips", "tumbles", "sebi order", "pledge", "52-week low", "crash",
    "lower", "warning", "outflows", "concern", "investigation", "fire", "strike", "shutdown", "profit falls",
]


def headline_sentiment(text: str) -> float:
    t = " " + text.lower() + " "
    pos = sum(1 for w in POSITIVE if re.search(r"\b" + re.escape(w) + r"\b", t))
    neg = sum(1 for w in NEGATIVE if re.search(r"\b" + re.escape(w) + r"\b", t))
    if pos + neg == 0:
        return 0.0
    return (pos - neg) / (pos + neg)


def fetch_news(company: str, symbol: str, days: int = 7, limit: int = 15) -> pd.DataFrame:
    """Returns DataFrame[published, title, source, link, sentiment]."""
    if demo_mode():
        demo = [
            (f"{company} shares jump after strong quarterly profit growth", "Demo Wire"),
            (f"Brokerage upgrades {company}, raises target price", "Demo Markets"),
            (f"{company} board to consider dividend next week", "Demo Exchange"),
            (f"{company} slips as sector sees profit booking", "Demo Times"),
        ]
        now = pd.Timestamp.now(tz="UTC")
        return pd.DataFrame([{
            "published": now - pd.Timedelta(hours=6 * i), "title": t, "source": s, "link": "#",
            "sentiment": headline_sentiment(t)} for i, (t, s) in enumerate(demo)])

    import feedparser
    q = f'"{company}" OR "{symbol}" share when:{days}d'
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q)
           + "&hl=en-IN&gl=IN&ceid=IN:en")
    try:
        feed = feedparser.parse(url)
    except Exception as e:
        log.warning("News failed %s: %s", symbol, e)
        return pd.DataFrame(columns=["published", "title", "source", "link", "sentiment"])
    rows = []
    for e in feed.entries[:limit]:
        title = e.get("title", "")
        src = e.get("source", {}).get("title", "") if isinstance(e.get("source"), dict) else ""
        if src and title.endswith(" - " + src):
            title = title[: -len(" - " + src)]
        try:
            pub = pd.Timestamp(datetime(*e.published_parsed[:6], tzinfo=timezone.utc))
        except Exception:
            pub = pd.NaT
        rows.append({"published": pub, "title": title, "source": src, "link": e.get("link", ""),
                     "sentiment": headline_sentiment(title)})
    return pd.DataFrame(rows, columns=["published", "title", "source", "link", "sentiment"])


def aggregate_sentiment(news: pd.DataFrame) -> float:
    """Recency-weighted average sentiment in [-1, 1]. 0 when no news."""
    if news is None or news.empty:
        return 0.0
    now = pd.Timestamp.now(tz="UTC")
    age_h = news["published"].apply(lambda p: (now - p).total_seconds() / 3600 if pd.notna(p) else 168)
    w = 1 / (1 + age_h / 24)
    return float((news["sentiment"] * w).sum() / w.sum()) if w.sum() else 0.0


def market_news(limit: int = 15) -> pd.DataFrame:
    return fetch_news("Sensex Nifty", "stock market", days=2, limit=limit)
