"""Where the trade log and picks history are saved.

If GSHEET_URL and GSHEET_TOKEN are set (Streamlit secrets or environment variables),
tables are stored in your Google Sheet through the Apps Script in google_sheet_backend.gs.
Otherwise they are saved as CSV files in the data/ folder.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pandas as pd
import requests


class StorageError(RuntimeError):
    pass


_cache: dict[str, tuple[float, pd.DataFrame]] = {}
CACHE_SECONDS = 20


def _remote() -> tuple[str, str] | None:
    url, token = os.environ.get("GSHEET_URL"), os.environ.get("GSHEET_TOKEN")
    if not (url and token):
        try:
            import streamlit as st
            url = url or st.secrets.get("GSHEET_URL")
            token = token or st.secrets.get("GSHEET_TOKEN")
        except Exception:
            pass
    return (url, token) if url and token else None


def label() -> str:
    return "Google Sheet" if _remote() else "local CSV files (data/ folder)"


def read_table(name: str, cols: list[str], csv_path: Path) -> pd.DataFrame:
    """Raises StorageError if the Google Sheet can't be read (so we never overwrite it with nothing)."""
    rem = _remote()
    if not rem:
        if csv_path.exists():
            df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
        else:
            df = pd.DataFrame(columns=cols)
    else:
        hit = _cache.get(name)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1].copy()
        url, token = rem
        try:
            r = requests.get(url, params={"token": token, "sheet": name}, timeout=30)
            r.raise_for_status()
            payload = r.json()
        except Exception as e:
            raise StorageError(f"Could not read the Google Sheet ({type(e).__name__}). "
                               "Check GSHEET_URL in your secrets and that the web app is deployed "
                               "with access 'Anyone'.") from e
        if "error" in payload:
            raise StorageError(f"Google Sheet refused the request: {payload['error']}. "
                               "The token in Streamlit secrets must match TOKEN in the Apps Script.")
        vals = payload.get("values") or []
        if vals and any(str(v).strip() for v in vals[0]):
            df = pd.DataFrame(vals[1:], columns=[str(c) for c in vals[0]])
        else:
            df = pd.DataFrame(columns=cols)
        _cache[name] = (time.time(), df.copy())
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    return df[cols].replace({None: ""})


def write_table(name: str, df: pd.DataFrame, cols: list[str], csv_path: Path):
    df = df.reindex(columns=cols)
    rem = _remote()
    if not rem:
        df.to_csv(csv_path, index=False)
        return
    url, token = rem
    clean = df.astype(object).where(pd.notna(df), "")
    values = [cols] + [[("" if v is None else str(v)) for v in row] for row in clean.itertuples(index=False)]
    try:
        r = requests.post(url, data=json.dumps({"token": token, "sheet": name, "values": values}),
                          headers={"Content-Type": "text/plain"}, timeout=60)
        r.raise_for_status()
        payload = r.json()
    except Exception as e:
        raise StorageError(f"Could not save to the Google Sheet ({type(e).__name__}).") from e
    if "error" in payload:
        raise StorageError(f"Google Sheet refused the save: {payload['error']}")
    _cache[name] = (time.time(), df.astype(object).where(pd.notna(df), "").copy())
