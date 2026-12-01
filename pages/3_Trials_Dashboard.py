"""Hub page 3 — the live ClinicalTrials.gov dashboard.

Reuses the exact fetch + aggregation + rendering from
clinicaltrials_client/app.py (imported, not duplicated) so this page and the
standalone `streamlit run app.py` stay identical.

NOTE: flight_scorer/app.py and clinicaltrials_client/app.py are both named
``app``. In the shared multipage process a plain ``import app`` would resolve to
whichever loaded first, so we load the dashboard module under a unique name via
importlib, after putting its folder on sys.path (so its ``import clinicaltrials``
resolves).
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

import streamlit as st

# Make the hub root importable so the shared chrome resolves on every page.
_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import branding  # noqa: E402  (path set above)

st.set_page_config(page_title="Trials Dashboard", page_icon="📊", layout="wide")

branding.render_header()

_APP_DIR = _ROOT / "clinicaltrials_client"
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

if "trials_dashboard_app" in sys.modules:
    _mod = sys.modules["trials_dashboard_app"]
else:
    _spec = importlib.util.spec_from_file_location(
        "trials_dashboard_app", _APP_DIR / "app.py")
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules["trials_dashboard_app"] = _mod
    _spec.loader.exec_module(_mod)  # type: ignore[union-attr]

_mod.render(st)

branding.render_footer()
