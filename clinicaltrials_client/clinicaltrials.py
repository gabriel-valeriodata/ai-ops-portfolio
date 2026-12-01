"""Live client for the ClinicalTrials.gov v2 API (https://clinicaltrials.gov/api/v2).

No API key required. This module is deliberately Streamlit-free so it can be
imported and exercised headless. Everything here is pure I/O + normalization:

    fetch_studies(...) -> FetchResult          # raw paginated fetch (never raises)
    normalize_study(raw) -> dict               # tolerant flattening of one study
    fetch_topic(topic_query, ...) -> FetchResult  # convenience for a dashboard topic

Design goals:
  * ACTUALLY call the source live on every (uncached) invocation.
  * Survive real API messiness: pagination via ``nextPageToken`` (with a sane
    cap), missing/optional fields, timeouts, non-200 responses, and empty
    result sets -- WITHOUT raising. Callers get a ``FetchResult`` whose ``error``
    is populated instead of an exception, so a UI can degrade gracefully.
"""
from __future__ import annotations

import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import requests
from requests.adapters import HTTPAdapter

try:  # urllib3 ships with requests; guard the import path just in case.
    from urllib3.util.retry import Retry
except Exception:  # pragma: no cover - defensive
    Retry = None  # type: ignore

API_BASE = "https://clinicaltrials.gov/api/v2"
STUDIES_ENDPOINT = f"{API_BASE}/studies"

# Descriptive UA: default python-requests UAs are a common throttle target.
USER_AGENT = "TrialsDashboard/1.0 (ClinicalTrials.gov v2 client)"
_HEADERS = {"Accept": "application/json", "User-Agent": USER_AGENT}

# Only the fields the dashboard actually uses. Asking for a tight projection
# keeps payloads small and the fetch fast.
FIELDS = [
    "NCTId",
    "BriefTitle",
    "OverallStatus",
    "Phase",
    "StudyType",
    "LeadSponsorName",
    "LeadSponsorClass",
    "LastUpdatePostDate",
    "StartDate",
    "EnrollmentCount",
]

# "Active" = trials that are open or running (decision-useful for anyone
# tracking the live competitive/landscape picture).
ACTIVE_STATUSES = [
    "RECRUITING",
    "NOT_YET_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "ACTIVE_NOT_RECRUITING",
]

# v2 phase enum -> human label (kept consistent with app.PHASE_ORDER).
_PHASE_LABELS = {
    "EARLY_PHASE1": "Early Phase 1",
    "PHASE1": "Phase 1",
    "PHASE2": "Phase 2",
    "PHASE3": "Phase 3",
    "PHASE4": "Phase 4",
    "NA": "N/A",
}

DEFAULT_PAGE_SIZE = 200
DEFAULT_MAX_PAGES = 10  # cap: <= 2000 studies; plenty for these niches, bounded cost
# (connect, read) seconds. Bounding the connect phase separately keeps a stalled
# TCP handshake from eating the whole budget; the generous read window absorbs
# the occasional CT.gov latency spike (observed on the ICU query).
DEFAULT_TIMEOUT: tuple[int, int] = (5, 30)


def _build_session() -> requests.Session:
    """A requests.Session with urllib3 retry/backoff for transient failures
    (HTTP 429/5xx and connection blips). Keeps a single live attempt's
    graceful-degradation contract while surviving rate-limit/transient blips."""
    s = requests.Session()
    s.headers.update(_HEADERS)
    if Retry is not None:
        retry = Retry(
            total=3,
            connect=3,
            read=3,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
    return s


@dataclass
class FetchResult:
    """Outcome of a live fetch. ``error`` is None on success; on failure the
    studies list is whatever we managed to collect before the failure (often
    empty), so the caller never has to handle an exception."""

    studies: list[dict[str, Any]] = field(default_factory=list)
    total_count: Optional[int] = None
    pages_fetched: int = 0
    truncated: bool = False
    error: Optional[str] = None
    fetched_at: str = ""  # ISO-8601 UTC timestamp, set when the fetch finishes
    query: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def count(self) -> int:
        return len(self.studies)


def _dig(d: Any, *keys: str, default: Any = None) -> Any:
    """Safely walk nested dicts; return ``default`` the moment anything is
    missing or not a dict. The v2 payloads nest 4-5 levels deep, and any module
    can be absent on a given study, so every access has to be defensive."""
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
        if cur is None:
            return default
    return cur


def _year_of(date_str: str) -> Optional[int]:
    """v2 dates are 'YYYY-MM-DD' or 'YYYY-MM'; tolerate either, else None."""
    if not date_str or not isinstance(date_str, str):
        return None
    head = date_str[:4]
    return int(head) if head.isdigit() else None


def normalize_study(raw: dict[str, Any]) -> dict[str, Any]:
    """Flatten one raw v2 study into a flat, plotting-friendly record. Every
    field is optional in the source, so missing values become None / "" / [] and
    are surfaced as the literal "Unknown"/"N/A" buckets rather than crashing."""
    ps = raw.get("protocolSection", {}) if isinstance(raw, dict) else {}

    nct_id = _dig(ps, "identificationModule", "nctId", default="") or ""
    title = _dig(ps, "identificationModule", "briefTitle", default="") or ""
    status = _dig(ps, "statusModule", "overallStatus", default="") or "UNKNOWN"
    start_date = _dig(ps, "statusModule", "startDateStruct", "date", default="") or ""
    last_update = _dig(ps, "statusModule", "lastUpdatePostDateStruct", "date", default="") or ""
    sponsor = _dig(ps, "sponsorCollaboratorsModule", "leadSponsor", "name", default="") or "Unknown"
    sponsor_class = _dig(ps, "sponsorCollaboratorsModule", "leadSponsor", "class", default="") or "UNKNOWN"
    study_type = _dig(ps, "designModule", "studyType", default="") or "UNKNOWN"
    enrollment = _dig(ps, "designModule", "enrollmentInfo", "count")

    phases = _dig(ps, "designModule", "phases", default=[])
    if not isinstance(phases, list):
        phases = []
    # Collapse the phases list to one human label. Observational/device trials
    # legitimately have no phase -> "N/A"; missing -> "Unknown".
    if not phases:
        phase_label = "N/A" if study_type == "OBSERVATIONAL" else "Unknown"
    elif phases == ["NA"]:
        phase_label = "N/A"
    else:
        phase_label = "/".join(_PHASE_LABELS.get(p, p.title()) for p in phases)

    try:
        enrollment_val = int(enrollment) if enrollment is not None else None
    except (TypeError, ValueError):
        enrollment_val = None

    return {
        "nct_id": nct_id,
        "title": title,
        "status": status,
        "phase": phase_label,
        "study_type": study_type,
        "sponsor": sponsor,
        "sponsor_class": sponsor_class,
        "start_date": start_date,
        "start_year": _year_of(start_date),
        "last_update": last_update,
        "last_update_year": _year_of(last_update),
        "enrollment": enrollment_val,
        "url": f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else "",
    }


def fetch_studies(
    *,
    query_cond: Optional[str] = None,
    query_term: Optional[str] = None,
    statuses: Optional[list[str]] = None,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: int = DEFAULT_MAX_PAGES,
    timeout: Any = DEFAULT_TIMEOUT,
    session: Optional[requests.Session] = None,
) -> FetchResult:
    """Live, paginated fetch against /api/v2/studies. NEVER raises.

    Pagination follows ``nextPageToken`` until exhausted or ``max_pages`` (the
    safety cap) is hit; ``truncated`` flags the cap. Network/HTTP/JSON failures
    are caught and reported via ``FetchResult.error`` while preserving any pages
    already collected.
    """
    params_base: dict[str, Any] = {
        "fields": ",".join(FIELDS),
        "pageSize": max(1, min(int(page_size), 1000)),
    }
    if query_cond:
        params_base["query.cond"] = query_cond
    if query_term:
        params_base["query.term"] = query_term
    if statuses:
        # v2 accepts a pipe-separated OR list for filter.overallStatus.
        params_base["filter.overallStatus"] = "|".join(statuses)

    result = FetchResult(query=dict(params_base, countTotal="true"))
    own_session = session is None
    sess = session or _build_session()
    page_token: Optional[str] = None

    try:
        for page_idx in range(max_pages):
            params = dict(params_base)
            # countTotal is only meaningful on the first request; sending it on
            # every page is redundant server-side work.
            if page_idx == 0:
                params["countTotal"] = "true"
            if page_token:
                params["pageToken"] = page_token
            try:
                resp = sess.get(STUDIES_ENDPOINT, params=params, timeout=timeout)
            except requests.exceptions.Timeout:
                result.error = f"Request timed out (connect/read={timeout}) on page {page_idx + 1}."
                break
            except requests.exceptions.RequestException as exc:
                result.error = f"Network error: {exc}"
                break

            if resp.status_code != 200:
                snippet = (resp.text or "")[:200].replace("\n", " ")
                result.error = f"API returned HTTP {resp.status_code}: {snippet}"
                break

            try:
                payload = resp.json()
            except ValueError:
                result.error = "API returned a non-JSON body."
                break

            if result.total_count is None:
                tc = payload.get("totalCount")
                if isinstance(tc, int):
                    result.total_count = tc

            raw_studies = payload.get("studies")
            if not isinstance(raw_studies, list):
                raw_studies = []
            for raw in raw_studies:
                try:
                    result.studies.append(normalize_study(raw))
                except Exception:
                    # One malformed record must never sink the whole fetch.
                    continue

            result.pages_fetched = page_idx + 1
            page_token = payload.get("nextPageToken")
            if not page_token:
                break
        else:
            # Loop exhausted the page cap without consuming nextPageToken.
            if page_token:
                result.truncated = True
    finally:
        if own_session:
            sess.close()
        result.fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    return result


def fetch_topic(
    topic_query: str,
    *,
    active_only: bool = True,
    max_pages: int = DEFAULT_MAX_PAGES,
    timeout: Any = DEFAULT_TIMEOUT,
) -> FetchResult:
    """Convenience wrapper a dashboard can call per topic (sepsis / ICU / RPM)."""
    return fetch_studies(
        query_cond=topic_query,
        statuses=ACTIVE_STATUSES if active_only else None,
        max_pages=max_pages,
        timeout=timeout,
    )


if __name__ == "__main__":  # manual live smoke test
    print("Live fetch: active sepsis trials ...")
    t0 = _time.time()
    r = fetch_topic("sepsis", max_pages=2)
    dt = _time.time() - t0
    print(f"  ok={r.ok} error={r.error}")
    print(f"  total_count(server)={r.total_count} collected={r.count} "
          f"pages={r.pages_fetched} truncated={r.truncated} in {dt:.1f}s")
    print(f"  fetched_at={r.fetched_at}")
    for s in r.studies[:3]:
        print(f"   - {s['nct_id']} [{s['status']}/{s['phase']}] {s['title'][:70]}")
    print("\nError-path: bogus condition ...")
    b = fetch_topic("zzzznotarealcondition12345")
    print(f"  ok={b.ok} count={b.count} total_count={b.total_count} error={b.error}")
