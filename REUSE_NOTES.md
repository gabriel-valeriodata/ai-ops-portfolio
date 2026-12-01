# Reuse Notes

What each component in this repository does, its dependencies, and how to lift
it into a new project. Components are self-contained — no cross-imports between
them except where noted.

---

## `branding.py` — LinkedIn-style header/footer

**What:** A single Streamlit module that renders a professional profile-card
header (cover gradient, circular avatar, name/headline/LinkedIn CTA) and a slim
footer.

**Deps:** Streamlit only. No external image assets: the avatar is a CSS
monogram.

**To reuse:**
1. Copy `branding.py` to your hub root.
2. Edit the **Profile facts** block at the top (NAME, COMPANY, ROLE, HEADLINE,
   LOCATION, LINKEDIN_URL, MONOGRAM, palette constants).
3. Call `branding.render_header()` after `st.set_page_config(...)` and
   `branding.render_footer()` at the end of every page.

---

## `flight_scorer/` — transparent dollar-denominated itinerary scorer

**What:** A two-stage flight selection engine: (a) a **hard filter** that drops
any itinerary violating a constraint, (b) a **soft scorer** that converts every
preference into dollars and sums them into one "effective cost." Lowest wins.
Includes a CLI (`flight_tool.py`), a Streamlit UI (`app.py`), four data
sources (curated sample / synthetic generator for any city / experimental live
via vendored `fast-flights` + cloakbrowser stealth fetcher / the **LetsFG API**
adapter, `fares_letsfg.py`), a pure `run_pipeline()` that's testable headless,
and a **booking-URL generator** (`booking_urls.py`) that turns a scored
itinerary into clickable Google Flights + airline-direct search links — plus the
real per-offer booking link when the LetsFG source supplied one.

**Deps:** Python stdlib for the CLI. Streamlit for the UI
(`requirements.txt`: streamlit, pandas). `pip install fast-flights` enables
`--live`. (A vendored copy in `_libs/` also works: `fares.py` adds it to
`sys.path`. The repository does not ship it.)
**Optional:** `playwright` + the `cloakbrowser` binary
(`cloakbrowser install`) for the stealth live fetcher (`cloakbrowser_fetcher.py`)
— falls back to `primp` if unavailable.

**To reuse:**
1. Copy the whole folder.
2. Edit `brief.py` — it's pure data (hard constraints + dollar weights). Swap
   in a different trip and the filter/scorer work unchanged.
3. `python flight_tool.py` runs the CLI on the current brief; the Streamlit
   `app.py` exposes the same pipeline with an editable form + data-source
   selector.
4. The pure pipeline: `app.run_pipeline(app.default_params())` returns a dict
   with `recommended`, `runner_up`, `unsatisfied`, `weights` — no Streamlit
   calls in the logic, so it's CI-testable.

**Key insight:** dollar-denominating every trade-off is what makes the pick
explainable. The budget + $400 avoidance cap + $250 connection penalty + $25
loyalty credit all sum into one number, so "we paid $X here to avoid Y" is a
real sentence you can say on a call. The synthetic generator proves the
scorer isn't overfit to one trip — it generates believable fares for any
origin/dest/date pair.

**Adding real booking (research completed June 2026, fact-checked):**
see `flight_scorer/research/SYNTHESIS.md` for the consolidated report. A
second pass of fact-checkers tested every claim against live pages. Bottom
line (corrected):

- **Amadeus Self-Service is closed to new sign-ups.** The portal is being
  decommissioned July 17, 2026; `/register` already returns "Page does not
  exist." Enterprise-only now.
- **Duffel is the only remaining self-serve booking API** — but materially
  worse than the initial report claimed: real all-in cost is ~5% (not "$3 +
  1%" — Stripe processing + supplier surcharges sit on top), only 141
  airlines not 300+ (112 route through Travelport GDS with weaker
  fare-brand data), the Python SDK is archived/explicitly unsupported, and
  **basic-economy filtering is unreliable** (no normalized `fare_type` enum;
  must infer from `conditions.*.allowed` booleans which can be null on
  Travelport content — the same "best-effort" problem the project already
  rejected `fast-flights` for).
- **Scraping checkout is confirmed a dead end** (12 sources checked, no
  working browser-automation booking exists; the one repo that goes past
  search stops at payment).

If booking is built: use Duffel via raw `requests`/`httpx` (not the archived
SDK), behind Managed Content, with explicit accepted risks. **Validate the
blocker first:** fetch Duffel test offers for the project's actual routes and
check whether `conditions.change_before_departure.allowed` and
`conditions.refund_before_departure.allowed` are reliably populated — if
null on Travelport content, the hard "no basic economy" rule cannot be
enforced via Duffel either.

**Realistic fallback — generate a booking URL instead of API-booking:**
since automated end-to-end booking isn't built, the viable middle ground is to
score the flight, then hand the user a clickable URL to book it themselves. See
`research/DEEPLINK_SYNTHESIS.md` for the consolidated report. Best path:
**Google Flights `?tfs=` URL** via `fast_flights.create_query(...).url()`
(zero new deps, multi-city verified working live — the user lands on Google
Flights with all legs pre-filled, clicks the scored flight, Google redirects
to the airline). Secondary: **airline-direct search URLs** (United verified
working `united.com/en/us/fsr/choose-flights?f=&t=&d=...`, Southwest
verified — others need browser verification). For these search-URL paths no
link lands on a specific flight ready to book — that gap is permanent by design
for *airline/Google* links (carriers don't expose flight-level deep links). The
LetsFG source is the exception: it returns a real per-offer `booking_url` (see
below).
**Already implemented** in `booking_urls.py` (`all_booking_urls(...)`), wired
into both `flight_tool.py` (CLI prints links) and `app.py` (Streamlit
`st.link_button` in the Recommended tab).

**LetsFG API — evaluated + adopted as a time-saver (July 2026):**
[github.com/LetsFG/LetsFG](https://github.com/LetsFG/LetsFG) fronts 400+ airlines
behind one search API and returns a per-offer `booking_url` straight to the
airline/OTA. **Validated the blocker first** (the same test that sank Duffel):
its schema — confirmed against `openapi.yaml`, `models/flights.py`, and a live
sandbox payload — exposes **no fare-brand / basic-economy field**, only
`cabin_class` (economy/premium/business/first) and a free-text `conditions`
dict. So LetsFG **cannot** enforce the no-basic-economy HARD filter any better
than `fast-flights` did. Adopted anyway — not for the hard filter, but as a
**time-saver**: a clean search source (no stealth browser, no Google
bot-blocking) plus a real booking link. Implemented in `fares_letsfg.py`
(`get_fares(brief, letsfg=True)`; CLI `--letsfg`; UI source "LetsFG API
(sandbox)"). Segments come in as `basic_economy=None`, so the existing
`fare_unverified` plumbing surfaces the caveat instead of hiding it.
- **Auth/endpoint:** defaults to the FREE, no-auth **sandbox** (real schema,
  synthetic data — good for wiring/tests at zero cost). Swap to live with
  `LETSFG_SEARCH_URL` (→ prod `/v1/flights/search`) + `LETSFG_API_KEY`
  (→ `X-API-Key`) — no code change. Sandbox fares are implausible, so a sandbox
  run proves the plumbing, not a bookable pick.
- **Gotcha:** letsfg.co sits behind Cloudflare, which 403-bans the default
  `Python-urllib` User-Agent (error 1010). `fares_letsfg` sends a browser UA
  (override via `LETSFG_USER_AGENT`) — required for the API to respond at all.
- **Deliberately NOT adopted:** the free tier's Twitter/X-challenge token, the
  concierge booking cut (whatever the current rate — see pricing note below),
  and the automated `book` flow. We use search + `booking_url` only.

**Before relying on LetsFG in production** (from public launch feedback, July 2026):
- **It is still scraping.** The service runs agents that search other travel
  sites and compare prices; the aggregation is closed server-side (the GitHub
  repo holds thin clients). It has the same fragility as any browser-based
  scraper, including our own experimental `fares_fli` path.
- **Verify prices.** Early users reported price errors, especially in premium
  cabins. The sandbox proves the plumbing, not the prices.
- **Check the terms.** Scraping-based aggregation can conflict with the source
  sites' terms of service. Weigh that as a dependency risk.
- **Plan for the paid API.** The free tier needs an interactive Twitter/X
  challenge. Anything non-interactive needs the paid Developer API
  (`X-API-Key`), which is what `fares_letsfg` already supports.
- **Verify pricing live.** The pricing model changed after launch and differs
  from the repo README.
- **Positioning:** LetsFG optimizes **price only**. Our dollar-denominated
  `scoring.py` weighs time, layovers, airline, and comfort. Clean split:
  **LetsFG = a data source; our scorer = the decision layer on top.**

**Reusable files:**
- `brief.py` — the trip brief as data (the only file to edit per-trip)
- `scoring.py` — hard filter + dollar scorer (brief-agnostic)
- `fares.py` — normalized schema + source adapter
- `fares_sample.py` / `fares_synthetic.py` / `fares_fli.py` / `fares_letsfg.py`
  — four sources (`fares_fli.py` uses `cloakbrowser_fetcher.py` for the stealth
  live path; `fares_letsfg.py` calls the LetsFG API — sandbox by default, live
  via `LETSFG_SEARCH_URL` / `LETSFG_API_KEY` — and carries a per-offer booking_url)
- `flight_tool.py` — CLI entry point (prints booking URLs after the recommendation)
- `app.py` — Streamlit UI + pure `run_pipeline()` / `default_params()`
  (renders booking URLs as `st.link_button` in the Recommended tab)
- `booking_urls.py` — Google Flights `tfs=` + airline-direct URL generator
  (the realistic booking fallback; see `research/DEEPLINK_SYNTHESIS.md`)
- `cloakbrowser_fetcher.py` — stealth Chromium wrapper (Playwright +
  cloakbrowser) replacing the default primp fetcher for live fare fetching;
  also `verify_url()` for confirming airline-direct URLs load real pages
  (not anti-bot challenges)
- `_libs/` — optional vendored fast-flights (not in the repository; `pip install
  fast-flights` instead)

---

## `clinicaltrials_client/` — ClinicalTrials.gov v2 live client + dashboard

**What:** A Streamlit-free live API client (`clinicaltrials.py`) that calls
the CT.gov v2 `/studies` endpoint with `nextPageToken` pagination, tolerant
parsing, and robust error handling (returns a `FetchResult` instead of
raising). Plus `app.py` — pure aggregation functions + a thin `render(st)`
layer for the dashboard.

**Deps:** `requests`, `pandas`, `streamlit` (for the dashboard UI only).

**To reuse:**
1. Copy the folder.
2. `clinicaltrials.py` is a standalone client — `python clinicaltrials.py`
   is a smoke test that prints a live sample + the error path. Import
   `fetch_studies()` / `FetchResult` for programmatic use.
3. `app.py` exposes `aggregate()`, `kpis()`, `by_*()` (pure, testable) and
   `render(st)` (Streamlit layer). Edit the condition query string at the
   top of `clinicaltrials.py` (`DEFAULT_QUERY`) to track a different disease
   space.

**Key insight:** the dashboard surfaces ~7 decision-useful cuts, not a raw
dump. The "so what" per view matters: recruitment status = where a patient
can enroll today; top sponsors gated to >=2 trials = competitive landscape
(or the fragmentation fact); trial starts per completed year = momentum
(excluding partial/future years so a half-elapsed year isn't misread as a
peak). A `FetchResult` with `.ok` / `.error` / `.studies` means the client
never raises — errors surface as a banner, not a crash.

---

## `second_brain_plan.md` — company knowledge-system strategy

**What:** A short strategy doc for building a company "second brain" on
the capture → extract → route → canonical-store → retrieve spine. Covers
five sections (Capture / Organize / Retrieve / Maintain
/ Rollout) + a clinical-guardrails callout + a Mermaid diagram + a
consultant's-notes block. Written from the angle of someone who already
built and runs a personal second brain, so it ports a
*working* system rather than theorizing.

**Deps:** none (it's markdown). Renders on GitHub; the hub page renders the
Mermaid block via mermaid.js CDN.

**To reuse:** as a template for any "how should our company capture, organize,
and retrieve knowledge" engagement. The four spine principles are the
transferable part: (1) capture must be passive or it rots; (2) the LLM
extracts, deterministic code writes (provenance + dedup + ledger); (3)
staging → human promotion two-tier quality bar; (4) namespaced tagging with
precedence.

---

## The hub (`Home.py` + `pages/`) — multipage app

**What:** The pattern for tying multiple sub-apps into one app: a `Home.py`
entry point, `pages/` (Streamlit auto-discovers these), and shared `branding`
chrome.

**Deps:** Streamlit. No hosting setup ships with the repository: run it
locally, or on any server you control.

**To reuse:**
1. This repository root *is* the hub root: `streamlit run Home.py` serves all
   three tools.
2. To reuse it, copy `Home.py`, `pages/`, `branding.py`, `.streamlit/`, and
   `requirements.txt`, and drop your sub-apps as folders next to them.
3. Each page puts its sub-app folder on `sys.path` and calls that app's
   `render()`. Edit the folder name in each page for your sub-apps.
4. Page 3 uses `importlib.util` to load `app.py` under a unique name
   (`trials_dashboard_app`) because both sub-app folders name their module
   `app` and a plain `import app` would collide — reuse this pattern if your
   sub-apps also share a module name.
5. Page 1 (`1_Second_Brain.py`) renders a markdown doc with Mermaid
   promotion — reuse it for any "render a .md with diagrams" page.

**Key insight:** one multipage Streamlit app is less to run than N separate
apps. Pure `render()` functions in each sub-app's `app.py` mean the hub page
and the standalone `streamlit run app.py` stay identical — no duplicated
rendering logic. The `sys.path` + `importlib` tricks are the non-obvious
parts (Streamlit's multipage discovery doesn't give pages a clean import
scope).