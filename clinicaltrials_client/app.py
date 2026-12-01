"""Live ClinicalTrials.gov dashboard.

Same import-safe shape as flight_scorer/app.py: all the data shaping lives in PURE,
Streamlit-free functions (``aggregate``, ``kpis``, the ``by_*`` helpers) that take
a list of normalized study dicts and return DataFrames/numbers, so the whole
analytical layer is testable headless:

    import app, clinicaltrials as ct
    res = ct.fetch_topic("sepsis")
    agg = app.aggregate(res.studies)
    app.kpis(res, agg)            # -> dict of headline numbers

The ``st.*`` calls live only in ``render()`` / ``render(st)`` and run when this
module is the Streamlit entry script (``streamlit run app.py``) or when the hub
page imports and calls ``render``.

What is worth showing: for a team tracking a clinical space, the live question is
"who is doing what, at what stage, and is the space heating up?" So we surface a
handful of decision-useful cuts -- recruitment status, trial phase, the sponsors
to watch, the academic-vs-industry split, multi-year momentum, and the most
recently-updated trials -- not a raw dump of 700 rows.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

import clinicaltrials as ct

# Curated presets for a few clinical spaces. query.cond drives the API.
TOPICS: dict[str, str] = {
    "Sepsis": "sepsis",
    "ICU monitoring": "ICU monitoring",
    "Remote patient monitoring": "remote patient monitoring",
}

# Canonical phase order so the phase chart reads left->early to right->late.
PHASE_ORDER = [
    "Early Phase 1", "Phase 1", "Phase 1/Phase 2", "Phase 2",
    "Phase 2/Phase 3", "Phase 3", "Phase 4", "N/A", "Unknown",
]

# Friendlier labels for the API's sponsor-class enum.
SPONSOR_CLASS_LABELS = {
    "INDUSTRY": "Industry",
    "NIH": "NIH",
    "FED": "U.S. Federal",
    "OTHER_GOV": "Other gov",
    "NETWORK": "Network",
    "OTHER": "Academic / other",
    "INDIV": "Individual",
    "UNKNOWN": "Unknown",
}


# --- Pure aggregation layer (no Streamlit) ----------------------------------
def to_frame(studies: list[dict[str, Any]]) -> pd.DataFrame:
    """Normalized studies -> DataFrame. Empty input yields an empty frame with
    the expected columns so downstream code never KeyErrors."""
    cols = ["nct_id", "title", "status", "phase", "study_type", "sponsor",
            "sponsor_class", "start_date", "start_year", "last_update",
            "last_update_year", "enrollment", "url"]
    if not studies:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(studies)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df[cols]


def _counts(df: pd.DataFrame, col: str, label_col: str, value_col: str = "trials") -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame({label_col: [], value_col: []})
    s = df[col].fillna("Unknown").replace("", "Unknown").value_counts()
    return pd.DataFrame({label_col: s.index, value_col: s.values})


def by_status(df: pd.DataFrame) -> pd.DataFrame:
    out = _counts(df, "status", "status")
    if not out.empty:
        out["status"] = out["status"].str.replace("_", " ").str.title()
    return out


_NON_PHASE = ("N/A", "Unknown")


def by_phase(df: pd.DataFrame) -> pd.DataFrame:
    """PHASED trials only (drops the N/A / Unknown buckets), canonically
    ordered. Observational/device-heavy niches are mostly phase-less, so the
    raw counts are dominated by one uninformative N/A bar; we chart only the
    trials where phase is a real maturity signal and surface the no-phase share
    separately (see ``phase_coverage``)."""
    out = _counts(df, "phase", "phase")
    if out.empty:
        return out
    out = out[~out["phase"].isin(_NON_PHASE)]
    if out.empty:
        return out.reset_index(drop=True)
    order = {p: i for i, p in enumerate(PHASE_ORDER)}
    out["_o"] = out["phase"].map(lambda p: order.get(p, len(PHASE_ORDER)))
    return out.sort_values("_o").drop(columns="_o").reset_index(drop=True)


def phase_coverage(df: pd.DataFrame) -> dict[str, int]:
    """How much of the sample actually carries a phase. Lets the UI decide
    between a phase bar (enough phased trials) and a study-type fallback (the
    space is observational and 'phase' is the wrong axis)."""
    if df.empty:
        return {"phased": 0, "observational": 0, "no_phase": 0, "total": 0}
    total = len(df)
    phased = int((~df["phase"].isin(_NON_PHASE)).sum())
    observational = int((df["study_type"] == "OBSERVATIONAL").sum())
    return {"phased": phased, "observational": observational,
            "no_phase": total - phased, "total": total}


def by_study_type(df: pd.DataFrame) -> pd.DataFrame:
    """Interventional vs Observational -- the real maturity axis for the
    device/monitoring niches where 'phase' is almost all N/A."""
    out = _counts(df, "study_type", "study_type")
    if not out.empty:
        out["study_type"] = out["study_type"].str.replace("_", " ").str.title()
    return out


def by_sponsor(df: pd.DataFrame, top_n: int = 12, min_trials: int = 2) -> pd.DataFrame:
    """Sponsors running at least ``min_trials`` active trials (excludes the
    'Unknown' bucket). These spaces are very fragmented -- most sponsors run a
    single trial -- so a chart of 1-trial stubs supports no 'who to watch'
    decision; gating to repeat players keeps the chart decision-useful (and the
    UI shows a fragmentation note when too few clear the bar)."""
    out = _counts(df, "sponsor", "sponsor")
    if out.empty:
        return out
    out = out[out["sponsor"].str.lower() != "unknown"]
    out = out[out["trials"] >= min_trials]
    return out.head(top_n).reset_index(drop=True)


def by_sponsor_class(df: pd.DataFrame) -> pd.DataFrame:
    out = _counts(df, "sponsor_class", "sponsor_class")
    if not out.empty:
        out["sponsor_class"] = out["sponsor_class"].map(
            lambda c: SPONSOR_CLASS_LABELS.get(c, c.title()))
    return out


def started_trials(df: pd.DataFrame) -> pd.DataFrame:
    """Subset that has ACTUALLY begun: not 'not yet recruiting' and with a start
    date on or before today. Future-dated / planned trials would otherwise
    inflate the current-year bar into a phantom peak."""
    if df.empty:
        return df
    d = df.copy()
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    # The API mixes "YYYY-MM" and "YYYY-MM-DD"; without ISO8601, pandas infers the
    # first row's format and turns every date in the other format into NaT.
    sd = pd.to_datetime(d["start_date"], errors="coerce", format="ISO8601")
    not_future = sd.notna() & (sd <= today)
    return d[(d["status"] != "NOT_YET_RECRUITING") & not_future]


def starts_per_year(df: pd.DataFrame, min_year: int = 2016) -> pd.DataFrame:
    """Trials that actually STARTED, per *completed* calendar year -- the
    momentum view. Excludes undated rows, not-yet-recruiting / future-dated
    starts, and the current incomplete year (a half-elapsed year reads as a
    false dip/peak), and clips to recent years so one ancient outlier doesn't
    flatten the trend."""
    started = started_trials(df)
    if started.empty:
        return pd.DataFrame({"year": [], "trials": []})
    yrs = pd.to_numeric(started["start_year"], errors="coerce").dropna().astype(int)
    cur_year = datetime.now(timezone.utc).year
    yrs = yrs[(yrs >= min_year) & (yrs < cur_year)]  # exclude current partial year
    if yrs.empty:
        return pd.DataFrame({"year": [], "trials": []})
    s = yrs.value_counts().sort_index()
    full = range(int(s.index.min()), int(s.index.max()) + 1)
    s = s.reindex(full, fill_value=0)
    return pd.DataFrame({"year": [str(y) for y in s.index], "trials": s.values})


def momentum_meta(df: pd.DataFrame, min_year: int = 2016) -> dict[str, int]:
    """Context for the momentum chart: the current (excluded) partial-year
    started count and the planned (not-yet-recruiting) backlog, so the caption
    can state what was carved out instead of hiding it."""
    cur_year = datetime.now(timezone.utc).year
    started = started_trials(df)
    cur_started = 0
    if not started.empty:
        sy = pd.to_numeric(started["start_year"], errors="coerce")
        cur_started = int((sy == cur_year).sum())
    planned = int((df["status"] == "NOT_YET_RECRUITING").sum()) if not df.empty else 0
    return {"min_year": min_year, "current_year": cur_year,
            "current_year_started": cur_started, "planned": planned}


def recently_updated(df: pd.DataFrame, top_n: int = 15) -> pd.DataFrame:
    """Most recently-updated active trials -- the 'what moved this week' table."""
    if df.empty:
        return df
    d = df.copy()
    d["_u"] = pd.to_datetime(d["last_update"], errors="coerce", format="ISO8601")
    d = d.sort_values("_u", ascending=False, na_position="last").head(top_n)
    out = d[["last_update", "nct_id", "status", "phase", "sponsor", "title", "url"]].copy()
    out["status"] = out["status"].str.replace("_", " ").str.title()
    return out.reset_index(drop=True)


def _days_since(date_str: str) -> Optional[int]:
    if not isinstance(date_str, str) or not date_str:
        return None
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - d).days


def aggregate(studies: list[dict[str, Any]]) -> dict[str, Any]:
    """One call -> every view's frame. Pure; safe on empty input."""
    df = to_frame(studies)
    return {
        "df": df,
        "status": by_status(df),
        "phase": by_phase(df),
        "phase_cov": phase_coverage(df),
        "study_type": by_study_type(df),
        "sponsor": by_sponsor(df),
        "sponsor_class": by_sponsor_class(df),
        "starts": starts_per_year(df),
        "momentum": momentum_meta(df),
        "recent": recently_updated(df),
    }


def kpis(result: "ct.FetchResult", agg: dict[str, Any]) -> dict[str, Any]:
    """Headline numbers. ``total_active`` prefers the server's countTotal (the
    true population) over the capped sample we pulled for the charts."""
    df: pd.DataFrame = agg["df"]
    sample = len(df)
    recruiting = int((df["status"] == "RECRUITING").sum()) if sample else 0
    not_yet = int((df["status"] == "NOT_YET_RECRUITING").sum()) if sample else 0
    updated_90 = 0
    if sample:
        def _updated_recently(s: Any) -> bool:  # compute _days_since once per row
            d = _days_since(s)
            return d is not None and d <= 90
        updated_90 = int(df["last_update"].map(_updated_recently).sum())
    late_phase = phased = 0
    if sample:
        late_phase = int(df["phase"].isin(["Phase 3", "Phase 4", "Phase 2/Phase 3"]).sum())
        phased = int((~df["phase"].isin(_NON_PHASE)).sum())
    sponsors = sponsor_max = 0
    if sample:
        named = df[df["sponsor"].str.lower() != "unknown"]["sponsor"]
        sponsors = int(named.nunique())
        sponsor_max = int(named.value_counts().max()) if not named.empty else 0
    return {
        "total_active": result.total_count if result.total_count is not None else sample,
        "sample": sample,
        "recruiting": recruiting,
        "not_yet": not_yet,
        "updated_90": updated_90,
        "late_phase": late_phase,
        "phased": phased,
        "sponsors": sponsors,
        "sponsor_max": sponsor_max,
    }


# --- Rendering layer (Streamlit) --------------------------------------------
def render(st=None) -> None:  # pragma: no cover - exercised under streamlit run
    """Render the dashboard into the current page. Does NOT call
    set_page_config, so it is safe to embed in the multipage hub.

    Accepts an optional ``st`` for symmetry with the hub's ``render(st)``
    contract; falls back to importing streamlit when called with no arg."""
    if st is None:
        import streamlit as st  # type: ignore

    # Cache the live fetch with a short TTL so the page is "fresh on load" but a
    # burst of reruns doesn't hammer the API. The Refresh button clears it.
    @st.cache_data(ttl=600, show_spinner=False)
    def _cached_fetch(topic_query: str, max_pages: int) -> dict[str, Any]:
        r = ct.fetch_topic(topic_query, max_pages=max_pages)
        return {
            "studies": r.studies, "total_count": r.total_count,
            "pages_fetched": r.pages_fetched, "truncated": r.truncated,
            "error": r.error, "fetched_at": r.fetched_at, "query": r.query,
        }

    st.title("Live Clinical Trials Dashboard")
    st.caption("Active trials in the selected clinical space, pulled LIVE from the "
               "ClinicalTrials.gov v2 API on load. A few decision-useful cuts -- "
               "status, phase, sponsors to watch, academic-vs-industry split, "
               "multi-year momentum, and what moved most recently.")

    with st.sidebar:
        st.header("Live data controls")
        topic_name = st.selectbox("Clinical space (query.cond)", list(TOPICS.keys()), index=0)
        custom = st.text_input("…or a custom condition", value="",
                               help="Overrides the preset. Maps to query.cond.")
        max_pages = st.slider("Max pages (200/page cap)", 1, 10, ct.DEFAULT_MAX_PAGES)
        if st.button("🔄 Refresh now", type="primary"):
            _cached_fetch.clear()
            st.rerun()
        st.caption("Auto-refreshes every 10 min (cache TTL); button forces it now.")

    topic_query = custom.strip() or TOPICS[topic_name]

    with st.spinner(f"Fetching live trials for “{topic_query}” …"):
        data = _cached_fetch(topic_query, max_pages)

    # Live, visible freshness banner.
    c1, c2 = st.columns([3, 1])
    c1.success(f"Fetched **{data['pages_fetched']}** page(s) for "
               f"**“{topic_query}”** — last fetch (UTC): **{data['fetched_at']}**")
    c2.metric("Pages pulled", data["pages_fetched"])

    if data["error"]:
        st.error(f"Live fetch problem: {data['error']}")
        if not data["studies"]:
            st.warning("No data to display. Try Refresh, a different space, or "
                       "check connectivity — the page stays up regardless.")
            return
        st.info("Showing the partial data collected before the error.")

    studies = data["studies"]
    if not studies:
        st.warning(f"No active trials matched “{topic_query}”. "
                   "Try a different clinical space or a broader term.")
        return

    # Reconstruct a light FetchResult-ish object for kpis().
    res = ct.FetchResult(studies=studies, total_count=data["total_count"],
                         pages_fetched=data["pages_fetched"],
                         truncated=data["truncated"], error=data["error"],
                         fetched_at=data["fetched_at"])
    agg = aggregate(studies)
    k = kpis(res, agg)

    truncated = data["truncated"]
    if truncated:
        st.warning(f"⚠️ Server reports **{k['total_active']:,}** active trials, but the page "
                   f"cap was hit: the KPIs and charts below are computed over a **sample of "
                   f"{k['sample']:,}** (the API's default order, not a random sample). Raise "
                   "**Max pages** in the sidebar for the full set.")

    # --- Headline KPIs ---
    # Bare counts don't give an instant takeaway, so each KPI carries a share so
    # it reads as an interpretation, not just a number. True period-over-period
    # deltas are infeasible for a stateless live dashboard (no stored history);
    # share-of-population is the honest, available context.
    sample = max(k["sample"], 1)
    denom_label = "of sample" if truncated else "of active"
    rec_pct = round(100 * k["recruiting"] / sample)
    upd_pct = round(100 * k["updated_90"] / sample)
    late_pct = round(100 * k["late_phase"] / k["phased"]) if k["phased"] else 0

    st.subheader("Headline")
    m = st.columns(5)
    m[0].metric("Active trials (total)", f"{k['total_active']:,}")
    m[1].metric("Recruiting now", f"{k['recruiting']:,}",
                delta=f"{rec_pct}% {denom_label}", delta_color="off")
    m[2].metric("Updated ≤90 days", f"{k['updated_90']:,}",
                delta=f"{upd_pct}% {denom_label}", delta_color="off")
    m[3].metric("Late-stage (Ph 2/3–4)", f"{k['late_phase']:,}",
                delta=f"{late_pct}% of phased", delta_color="off")
    m[4].metric("Distinct sponsors", f"{k['sponsors']:,}",
                delta=f"max {k['sponsor_max']} trials each", delta_color="off")
    st.caption(f"Not-yet-recruiting (planned): **{k['not_yet']:,}**. “Total” is the API’s "
               "countTotal; the share denominators and per-chart numbers use the fetched sample.")

    st.divider()

    # --- Row 1: status + phase ---
    r1 = st.columns(2)
    with r1[0]:
        st.markdown("**Recruitment status** — how much of the space is open to new patients?")
        sdf = agg["status"]
        if not sdf.empty:
            st.bar_chart(sdf.set_index("status"), horizontal=True, height=260)
        else:
            st.info("No status data.")
    with r1[1]:
        st.markdown("**Trial phase** — how mature is the interventional pipeline?")
        pdf = agg["phase"]
        cov = agg["phase_cov"]
        if not pdf.empty:
            st.bar_chart(pdf.set_index("phase"), height=260)
            st.caption(f"Phased trials only — **{cov['observational']:,}** of "
                       f"**{cov['total']:,}** in sample are observational (no phase).")
        else:
            # Degenerate for observational/device-heavy spaces (e.g. ICU
            # monitoring is ~100% phase-less): a one-bar N/A chart says nothing.
            # Study type is the real maturity axis here.
            st.info(f"Almost no phased trials in this space "
                    f"(**{cov['phased']:,}** of **{cov['total']:,}**) — it's "
                    "observational/device-led, so **study type** is the maturity signal:")
            stdf = agg["study_type"]
            if not stdf.empty:
                st.bar_chart(stdf.set_index("study_type"), height=200)

    # --- Row 2: sponsors + sponsor class ---
    r2 = st.columns([3, 2])
    with r2[0]:
        st.markdown("**Top sponsors** — who is most active in this space?")
        spdf = agg["sponsor"]
        if len(spdf) >= 3:
            st.bar_chart(spdf.set_index("sponsor"), horizontal=True, height=320)
            st.caption("Sponsors running ≥2 active trials (single-trial sponsors omitted).")
        else:
            # Fragmentation is itself the decision-useful signal: if almost no
            # one runs more than one trial, there is no 'who to watch' leader.
            st.info(f"**Highly fragmented — no dominant sponsor.** "
                    f"{k['sponsors']:,} distinct institutions, the busiest with only "
                    f"{k['sponsor_max']:,} active trial(s); few run more than one here.")
    with r2[1]:
        st.markdown("**Sponsor type** — academic, industry, and government mix.")
        scdf = agg["sponsor_class"]
        if not scdf.empty:
            st.bar_chart(scdf.set_index("sponsor_class"), height=320)
        else:
            st.info("No sponsor-class data.")

    # --- Row 3: momentum ---
    st.markdown("**Trial starts per year** — is the space heating up or cooling down?")
    yr = agg["starts"]
    mm = agg["momentum"]
    if not yr.empty:
        st.bar_chart(yr.set_index("year"), height=240)
        st.caption(
            f"Trials that **actually started** in completed years "
            f"{mm['min_year']}–{mm['current_year'] - 1} (older starts clipped at "
            f"{mm['min_year']}). Excludes undated rows and the partial current year "
            f"({mm['current_year']}: {mm['current_year_started']:,} started so far) plus "
            f"{mm['planned']:,} not-yet-recruiting (planned) trials, so a half-elapsed or "
            "planned year isn't misread as a peak.")
    else:
        st.info("No start-date data to plot for completed years.")

    st.divider()

    # --- Recently updated table ---
    st.subheader("Most recently updated active trials")
    rec = agg["recent"]
    if not rec.empty:
        st.dataframe(
            rec,
            hide_index=True,
            width="stretch",
            column_config={
                "last_update": st.column_config.TextColumn("Updated"),
                "nct_id": st.column_config.TextColumn("NCT ID"),
                "status": st.column_config.TextColumn("Status"),
                "phase": st.column_config.TextColumn("Phase"),
                "sponsor": st.column_config.TextColumn("Sponsor", width="medium"),
                "title": st.column_config.TextColumn("Title", width="large"),
                "url": st.column_config.LinkColumn("Open", display_text="↗"),
            },
        )
    else:
        st.info("No trials to list.")

    st.caption("Source: ClinicalTrials.gov v2 API · https://clinicaltrials.gov/data-api/api "
               "· no API key · fetched live with a 10-min cache TTL.")


def _under_streamlit() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:
        return False


def main() -> None:  # pragma: no cover - standalone `streamlit run app.py` entry
    import streamlit as st
    st.set_page_config(page_title="Trials Dashboard", page_icon="📊", layout="wide")
    render(st)


# Auto-run ONLY when this file is the Streamlit entry script. When imported
# (by the hub page or the headless tests), nothing renders on import.
if __name__ == "__main__" and _under_streamlit():
    main()
