"""Hub home page — one multipage Streamlit app for three operations tools.

This file is the entry point (the "Home" page). The tool pages live in pages/
and appear in the sidebar automatically.

Run locally:  streamlit run Home.py
"""
from __future__ import annotations

import streamlit as st

import branding

st.set_page_config(page_title="AI Ops Portfolio", page_icon="🧭", layout="wide")

branding.render_header()

st.title("AI Ops Portfolio")
st.caption("Three tools in one Streamlit app. Use the sidebar to open each one.")

st.markdown(
    """
| # | Tool | What it does |
|---|------|--------------|
| 1 | **Company "second brain" plan** | A written plan and structure diagram for company knowledge capture and retrieval |
| 2 | **Flight itinerary scorer** | Applies hard constraints, converts every preference to dollars, and picks the itinerary with the lowest effective cost |
| 3 | **Clinical trials dashboard** | Fetches active trials from ClinicalTrials.gov on load and shows status, phase, sponsors, and momentum |

👉 Open a tool from the **sidebar**.
"""
)

st.divider()
st.caption("One multipage Streamlit app. Run it locally with `streamlit run Home.py`.")

branding.render_footer()
