#!/usr/bin/env bash
# macOS / Linux launcher: creates a virtual environment on first run, then opens the app.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  ./.venv/bin/pip install --upgrade pip
  ./.venv/bin/pip install -r requirements.txt
fi
./.venv/bin/streamlit run app.py
