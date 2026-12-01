"""Shared site chrome — a LinkedIn-style profile header and a slim footer.

Both are pure rendering helpers built on `st.markdown(..., unsafe_allow_html=True)`
so they can be dropped onto every page of the multipage hub. Call
`render_header()` right after `st.set_page_config(...)` and `render_footer()` at
the very end of each page.

The look is a "professional profile card": a gradient cover banner with an
Automation · AI · APIs tagline, a circular monogram avatar, the name + headline,
location/company line, and a LinkedIn call-to-action. No external image assets:
the avatar is a CSS monogram, so the header renders the same offline.
"""
from __future__ import annotations

import streamlit as st

# --- Profile facts (single source of truth) ---------------------------------
NAME = "Gabriel Valerio Silva"
COMPANY = "Valerio Data Consulting"
ROLE = "Founder & Principal (sole proprietor)"
HEADLINE = (
    "AI &amp; Automation Specialist · Smart Systems with APIs, GPTs &amp; Data · "
    "Low-Code Integrations (Make, Airtable, Zapier) · BI &amp; Operational Efficiency"
)
LOCATION = "Brazil"
TAGLINE = "Automation · AI · APIs"
LINKEDIN_URL = "https://www.linkedin.com/in/gabriel-valerio-silva/"
MONOGRAM = "GV"

# Brand palette — echoes the hub theme primaryColor (#0E7C66) with a dark,
# tech-feeling cover gradient reminiscent of the profile banner.
_C_PRIMARY = "#0E7C66"
_C_PRIMARY_DK = "#0A5E4D"
_C_COVER_A = "#0B1F2A"
_C_COVER_B = "#103B45"
_C_INK = "#1A1A1A"
_C_MUTE = "#5B6B66"

_CSS = f"""
<style>
.vd-header {{
  margin: 0 0 1.25rem 0;
  border: 1px solid #E6EAE8;
  border-radius: 14px;
  overflow: hidden;
  background: #FFFFFF;
  box-shadow: 0 1px 3px rgba(16,40,35,.06);
}}
.vd-cover {{
  height: 132px;
  background:
    radial-gradient(120% 140% at 85% 10%, rgba(14,124,102,.55) 0%, rgba(14,124,102,0) 55%),
    linear-gradient(120deg, {_C_COVER_A} 0%, {_C_COVER_B} 60%, {_C_PRIMARY_DK} 100%);
  position: relative;
}}
.vd-cover-tag {{
  position: absolute;
  top: 16px; right: 22px;
  color: #CFF3E8;
  font-weight: 600;
  letter-spacing: .14em;
  font-size: .82rem;
  text-transform: uppercase;
  opacity: .92;
}}
.vd-cover-grid {{
  position: absolute; inset: 0;
  background-image:
    linear-gradient(rgba(255,255,255,.05) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.05) 1px, transparent 1px);
  background-size: 34px 34px;
  mask-image: linear-gradient(90deg, transparent, #000 40%, #000 100%);
}}
.vd-body {{ padding: 0 26px 20px 26px; position: relative; }}
.vd-avatar {{
  position: relative;
  width: 92px; height: 92px;
  border-radius: 50%;
  background: linear-gradient(135deg, {_C_PRIMARY} 0%, {_C_PRIMARY_DK} 100%);
  color: #fff;
  display: flex; align-items: center; justify-content: center;
  font-size: 2.1rem; font-weight: 700; letter-spacing: .02em;
  border: 4px solid #fff;
  box-shadow: 0 2px 6px rgba(16,40,35,.18);
  margin-top: -46px;
  overflow: hidden;
}}
.vd-name {{
  margin: 12px 0 2px 0;
  font-size: 1.5rem; font-weight: 700; color: {_C_INK};
  display: flex; align-items: center; gap: .4rem;
}}
.vd-badge {{
  font-size: .62rem; font-weight: 700; letter-spacing: .06em;
  color: {_C_PRIMARY}; background: rgba(14,124,102,.10);
  border: 1px solid rgba(14,124,102,.30);
  padding: 2px 7px; border-radius: 999px; text-transform: uppercase;
}}
.vd-headline {{ color: {_C_INK}; font-size: .98rem; line-height: 1.5; max-width: 760px; }}
.vd-meta {{ color: {_C_MUTE}; font-size: .88rem; margin-top: 6px; }}
.vd-cta {{
  display: inline-flex; align-items: center; gap: .45rem;
  margin-top: 12px;
  background: {_C_PRIMARY}; color: #fff !important;
  text-decoration: none; font-weight: 600; font-size: .9rem;
  padding: 7px 16px; border-radius: 999px;
  transition: background .15s ease;
}}
.vd-cta:hover {{ background: {_C_PRIMARY_DK}; }}

.vd-footer {{
  margin: 2.5rem 0 1rem 0;
  padding-top: 1rem;
  border-top: 1px solid #E6EAE8;
  display: flex; flex-wrap: wrap; gap: .4rem 1rem;
  align-items: center; justify-content: space-between;
  color: {_C_MUTE}; font-size: .85rem;
}}
.vd-footer a {{ color: {_C_PRIMARY}; text-decoration: none; font-weight: 600; }}
.vd-footer a:hover {{ text-decoration: underline; }}
.vd-footer .vd-foot-brand {{ font-weight: 600; color: {_C_INK}; }}
</style>
"""


def render_header() -> None:
    """Render the LinkedIn-style profile header. Call after set_page_config."""
    st.markdown(_CSS, unsafe_allow_html=True)
    st.markdown(
        f"""
<div class="vd-header">
  <div class="vd-cover">
    <div class="vd-cover-grid"></div>
    <div class="vd-cover-tag">{TAGLINE}</div>
  </div>
  <div class="vd-body">
    <div class="vd-avatar">{MONOGRAM}</div>
    <div class="vd-name">{NAME} <span class="vd-badge">Consulting</span></div>
    <div class="vd-headline">{HEADLINE}</div>
    <div class="vd-meta">{COMPANY} · {ROLE} &nbsp;·&nbsp; {LOCATION}</div>
    <a class="vd-cta" href="{LINKEDIN_URL}" target="_blank" rel="noopener">
      in · Connect on LinkedIn
    </a>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )


def render_footer() -> None:
    """Render the slim site footer. Call at the very end of each page."""
    st.markdown(
        f"""
<div class="vd-footer">
  <span><span class="vd-foot-brand">{COMPANY}</span> · {NAME}</span>
  <span>© 2026 · Built by {NAME} · <a href="{LINKEDIN_URL}" target="_blank" rel="noopener">LinkedIn</a></span>
</div>
""",
        unsafe_allow_html=True,
    )
