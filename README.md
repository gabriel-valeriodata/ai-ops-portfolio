# AI Ops Portfolio

Three working tools from AI-operations work, served as one multipage Streamlit app:

| Tool | What it does |
|------|--------------|
| [Flight itinerary scorer](#flight-itinerary-scorer) | Drops every itinerary that breaks a hard rule, prices every preference in dollars, and picks the lowest "effective cost". |
| [Clinical trials dashboard](#clinical-trials-dashboard) | Pulls active trials from the ClinicalTrials.gov v2 API on every load and shows a few decision-useful views. |
| [Company second-brain plan](#company-second-brain-plan) | A written plan for how a small company captures, organizes, and retrieves its knowledge. |

## Quick start

```bash
git clone https://github.com/gabriel-valeriodata/ai-ops-portfolio.git
cd ai-ops-portfolio
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run Home.py
```

Each tool also runs on its own:

```bash
python flight_scorer/flight_tool.py            # command line, standard library only
streamlit run flight_scorer/app.py             # flight scorer UI
python clinicaltrials_client/clinicaltrials.py # live API smoke test
streamlit run clinicaltrials_client/app.py     # dashboard only
```

---

## Flight itinerary scorer

![Flight scorer: recommended itinerary and effective-cost breakdown](docs/screenshots/flight_scorer.png)

"Find the cheapest flight" fails when the traveler's rules conflict. This tool
works in two stages:

1. **Hard filter.** Any itinerary that breaks a hard rule is dropped: a land-by
   time, a depart-after time, the layover window, or no basic economy.
2. **Dollar scorer.** Every soft preference becomes a dollar amount, and the
   amounts add up to one effective cost. The lowest effective cost wins.

```
effective_cost = ticket price
               + avoidance premium   (red-eye or 3+ h slower; one shared cap, $400)
               + $250 per connection (waived if no nonstop exists)
               + $40 per departure before 7:00
               + $75 per leg from a non-preferred airport
               - $25 per segment of loyalty credit
```

Because every term is in dollars, each choice has a plain explanation, for
example: "the runner-up costs $31 more and earns $25 less loyalty credit."

- **The brief is data.** `flight_scorer/brief.py` holds the legs, the hard
  rules, and the dollar weights. Edit that one file for a new trip.
- **Four fare sources:** a curated sample (default), a synthetic generator for
  any city pair, live Google Flights through `fast-flights` (experimental),
  and the LetsFG API sandbox.
- **The stealth fetcher is experimental and off by default.** The default
  source is the curated sample. Google Flights blocks plain HTTP clients, so
  the live source loads pages with a stealth Chromium browser
  (`flight_scorer/cloakbrowser_fetcher.py`) when Playwright and cloakbrowser
  are installed. Without them it uses a plain fetcher. If Google returns no
  flights, the tool falls back to the sample fares. Automated access can
  conflict with Google's terms of service, so use the live source only for
  personal testing.
- **Booking links.** The result includes a Google Flights link with every leg
  filled in, plus airline search links.
- **Research.** `flight_scorer/research/` holds two summary reports: booking
  APIs and scraping (Duffel, Amadeus), and booking-link formats. Both were
  fact-checked against live pages in June 2026. `REUSE_NOTES.md` covers LetsFG.

## Clinical trials dashboard

![Clinical trials dashboard: headline numbers and charts](docs/screenshots/trials_dashboard.png)

- Calls the ClinicalTrials.gov v2 `/studies` endpoint live, with page-token
  pagination and a 10-minute cache. No API key.
- The client never raises. It returns a `FetchResult`, and the page shows an
  error as a banner instead of a crash.
- Headline numbers plus six views, each with the question it answers:
  recruitment status, trial phase, top sponsors, sponsor type, trial starts
  per year, and the most recently updated trials.
- The starts-per-year chart counts only trials that started, in completed
  years, so a partial year does not look like a drop or a peak.
- Change the condition in the sidebar, or edit `DEFAULT_QUERY` in
  `clinicaltrials_client/clinicaltrials.py`.

## Company second-brain plan

![Second-brain plan: the capture-to-retrieve pipeline](docs/screenshots/second_brain.png)

[`second_brain_plan.md`](second_brain_plan.md) covers capture, organization,
retrieval, maintenance, and a 30-day rollout for a company with two product
lines. The core design: capture → LLM extraction → deterministic routing →
canonical store → retrieval with sources. The file renders on GitHub, and the
hub page draws its Mermaid diagram.

---

## Layout

```
Home.py, pages/         multipage hub (one page per tool)
branding.py             shared header and footer
flight_scorer/          itinerary scorer: CLI, Streamlit UI, fare sources, research
clinicaltrials_client/  ClinicalTrials.gov client + dashboard
second_brain_plan.md    knowledge-system plan
REUSE_NOTES.md          how to lift each component into another project
```

Each hub page imports the tool's own `render()` function, so the hub and the
standalone app show the same thing. See [`REUSE_NOTES.md`](REUSE_NOTES.md)
for per-component notes.

The repository ships no hosting setup. Run the app on your own machine, or put
it on your own server or domain with any host that can run
`streamlit run Home.py`.

## Author

Gabriel Valerio Silva, Valerio Data Consulting.
[LinkedIn](https://www.linkedin.com/in/gabriel-valerio-silva/)

## License

[MIT](LICENSE)
