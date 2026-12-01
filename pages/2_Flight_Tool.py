"""Hub page 2 — the flight itinerary scorer.

Reuses the exact pipeline + rendering from flight_scorer/app.py (imported, not
duplicated) so this page and the standalone `streamlit run app.py` stay identical.
"""
from __future__ import annotations

import pathlib
import sys

import streamlit as st

# Make the hub root importable so the shared chrome resolves on every page.
_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import branding  # noqa: E402  (path set above)

st.set_page_config(page_title="Flight Tool", page_icon="✈️", layout="wide")

branding.render_header()

# Make the flight scorer package importable, then reuse its render() (no set_page_config).
_APP_DIR = _ROOT / "flight_scorer"
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

import app  # noqa: E402  (path set above)

app.render()

branding.render_footer()
