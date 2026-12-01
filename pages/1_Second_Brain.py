"""Hub page 1 — the company "second brain" written plan.

Renders second_brain_plan.md as a *document*: prose at a readable measure,
and any ```mermaid fenced block promoted to an actual rendered diagram (Streamlit's
native markdown would otherwise show it as a code block). The .md stays a clean,
portable file that also renders correctly on GitHub.
"""
from __future__ import annotations

import pathlib
import re
import sys

import streamlit as st
import streamlit.components.v1 as components

# Make the hub root importable so the shared chrome resolves on every page.
_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import branding  # noqa: E402  (path set above)

st.set_page_config(page_title="Second Brain", page_icon="🧠", layout="wide")

branding.render_header()

# Scoped document styling — Streamlit's default markdown renders plainer than the
# intended editorial look, so we elevate headings, callouts, tables, and inline code
# to the hub's green brand. Targeting [data-testid="stMarkdownContainer"] keeps these
# rules off the branding header/footer (which use their own .vd-* classes).
st.markdown(
    """
<style>
  [data-testid="stMarkdownContainer"] h1 {
    color: #103B45; font-weight: 800; letter-spacing: -.01em;
  }
  [data-testid="stMarkdownContainer"] h2 {
    color: #0E7C66; margin-top: 2rem; padding-bottom: .3rem;
    border-bottom: 1px solid #E6EAE8;
  }
  [data-testid="stMarkdownContainer"] strong { color: #103B45; }
  [data-testid="stMarkdownContainer"] blockquote {
    border-left: 4px solid #0E7C66; background: #F0F8F5;
    border-radius: 0 8px 8px 0; padding: .7rem 1.1rem; margin: 1.1rem 0;
  }
  [data-testid="stMarkdownContainer"] code {
    background: rgba(14,124,102,.10); color: #103B45;
    border: 1px solid rgba(14,124,102,.22);
    padding: 1px 5px; border-radius: 4px; font-size: .86em;
  }
  [data-testid="stMarkdownContainer"] thead th {
    background: #F0F8F5; color: #103B45; font-weight: 600;
    border-bottom: 2px solid #0E7C66;
  }
  [data-testid="stMarkdownContainer"] tbody tr:nth-child(even) td { background: #FAFBFB; }
  [data-testid="stMarkdownContainer"] hr { border-top: 1px solid #E6EAE8; }
</style>
""",
    unsafe_allow_html=True,
)

_PLAN = _ROOT / "second_brain_plan.md"
_MERMAID = re.compile(r"```mermaid\n(.*?)\n```", re.DOTALL)


def _render_mermaid(code: str) -> None:
    """Render one Mermaid diagram via the mermaid.js CDN inside an iframe."""
    html = f"""
    <style>
      .mermaid {{ display: flex; justify-content: center; }}
      /* Cap the width so the tall flow's height is bounded/predictable (height ≈
         width × 1.9), which keeps it from clipping the fixed-height iframe on wide
         columns while still scaling down on narrow ones. */
      .mermaid svg {{ width: 100% !important; max-width: 640px !important; height: auto !important; }}
    </style>
    <div class="mermaid">{code}</div>
    <script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
    <script>
      mermaid.initialize({{
        startOnLoad: true,
        theme: "base",
        themeVariables: {{
          primaryColor: "#E8F3EF", primaryBorderColor: "#0E7C66",
          primaryTextColor: "#103B45", lineColor: "#5B6B66",
          fontFamily: "Inter, system-ui, sans-serif", fontSize: "16px"
        }},
        flowchart: {{ curve: "basis", nodeSpacing: 34, rankSpacing: 46 }}
      }});
    </script>
    """
    # Tall top-down diagram: width capped at 640px → height ≈ 1215px; +pad.
    components.html(html, height=1250, scrolling=False)


def _render_doc(md: str) -> None:
    """Stream the markdown, swapping each mermaid fence for a rendered diagram."""
    pos = 0
    for m in _MERMAID.finditer(md):
        before = md[pos:m.start()].strip()
        if before:
            st.markdown(before)
        _render_mermaid(m.group(1).strip())
        pos = m.end()
    tail = md[pos:].strip()
    if tail:
        st.markdown(tail)


# Constrain the document to a readable measure (a wide-stretched body hurts
# legibility); the header/footer chrome stays full width.
_left, _doc, _right = st.columns([1, 6, 1])
with _doc:
    if _PLAN.exists():
        _render_doc(_PLAN.read_text(encoding="utf-8"))
    else:
        st.info("The second-brain plan has not been written yet.")

branding.render_footer()
