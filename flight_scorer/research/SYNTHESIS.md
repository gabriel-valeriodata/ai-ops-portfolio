# Flight Booking — Research Synthesis (June 2026, corrected after fact-check)

Three parallel research passes (paid APIs, open-source projects, public
developer forums) produced an initial report. A second pass of three
fact-checkers then tested every claim against live pages. **Material
corrections were found** — the initial report oversold both Duffel and
Amadeus. This file is the corrected summary. The raw research notes are not
published.

---

## Bottom line (corrected)

The current `flight_scorer/` scores and ranks itineraries but cannot purchase
tickets. Adding real booking is **harder than the first pass suggested**.
Two paths remain, but both have material problems the initial research
glossed over. **Scraping checkout is confirmed a dead end** (fact-check
agent verified — no OSS project completes a purchase, the one that comes
closest stops at payment, and the AI-agent frameworks marketing "book a
flight" ship only search demos).

```
search/scoring (current) → booking API (Duffel — least bad, with caveats) → PNR + ticket
                              ↳ no viable fallback for airlines Duffel doesn't cover directly
```

---

## What the fact-check pass corrected

### Amadeus Self-Service — CLOSED for new sign-ups

The initial report claimed Amadeus Self-Service was "open for sign-up today."
**This is FALSE.** Live verification (June 29 2026):

- `developers.amadeus.com` displays a banner: **"Amadeus for Developers
  self-service portal will be decommissioned on July 17th, 2026. Enterprise
  APIs remain available via the Enterprise portal."**
- `/register` returns "Page does not exist" — **self-registration is closed.**
- The Flight Create Orders docs are still live (301-redirected, not 404) but
  now funnel new access through an unnamed "consolidator partner" or
  enterprise sales — not self-service.
- The `amadeus-python` SDK (v12.0.0, Mar 2025) hasn't had a commit in ~15
  months; the last 3 commits before its final release were all *removing*
  APIs — a wind-down pattern.

**Amadeus is no longer a self-service path.** It's enterprise-only as of
July 17, 2026. The initial report's "Path B" is dead for a solo dev. This
removes the second option and leaves Duffel as the only self-serve booking
API — which makes Duffel's problems (below) more consequential.

### Duffel — viable but materially worse than the initial report claimed

The initial report's headline ("$3 + 1%, 300+ airlines, real tickets,
self-serve, multi-city in one call") was the marketing surface. The
fact-check pass (reading the live Services Agreement + pricing fine print +
airline list) found 11 material problems. The most consequential:

1. **Real all-in cost is ~5%, not "$3 + 1%."** Stripe processing (~2.9% +
   $0.30) sits on top of the quoted fees, plus supplier card surcharges are
   passed through and disclaimed (§5.4). On a $300 ticket: $3 + $3 (1%) +
   ~$9 (Stripe) + possible surcharges ≈ $15. The pricing page does not
   disclose the Stripe passthrough; only the Services Agreement does.
2. **141 airlines, not 300+.** The live airline list shows **29 Direct
   Connect** (NDC) and **112 Travelport-routed** (GDS). The "300+" figure
   includes stays and/or codeshares. For the 112 Travelport airlines, fare
   brands and ancillaries are GDS-quality (weaker), and support escalates
   through Travelport to the airline, not direct.
3. **Basic-economy filtering is unreliable** — the project's hard rule. There
   is no normalized `fare_type` enum. `fare_brand_name` is free-text
   airline-supplied ("Basic," "Light," "Saver," "Economy Lite" —
   inconsistent). The only reliable signal is inferring from
   `conditions.change_before_departure.allowed` + `conditions.refund_before_departure.allowed`
   booleans, which can be null on Travelport content. **This is the same
   "best-effort" reliability problem the project already rejected
   `fast-flights` for.**
4. **Archived Python SDK (Sep 2024), explicitly unsupported**, last release
   Oct 2023, doesn't model the v2 API. You're writing raw `httpx`/`requests`
   calls regardless — the SDK is a dead end, not a shortcut.
5. **Chargeback/Fine liability flows to you regardless of Managed Content**
   (§4.5, §5.2f, §7.1A). Duffel can debit your Balance/Deposit/card-on-file
   within 24 hours.
6. **Excess search ratio (1500:1) is a suspension trigger, not just a fee**
   (§9.2b). A solo dev in dev/testing mode can hit this before launch.
7. **"Self-serve sign-up" ≠ "self-serve live booking."** KYC Verification
   gates live mode (§1.1). Marketing says "less than 1 minute"; the contract
   says otherwise.
8. **Multi-city booking in one order requires a single-airline offer
   covering all slices.** `include_split_ticket` (cross-airline) is gated
   behind a support request. Otherwise it's N orders × N fees.
9. **First-line support is on you (§3.5)**, with no guaranteed airline
   support priority.

**Net:** Duffel is the *least-bad* hosted flights API for a solo dev who
can't get their own IATA accreditation — but it is not "as good as claimed."
For a project with a **hard "no basic economy" rule**, problem #3 alone may
be disqualifying unless the conditions-boolean inference proves reliable in
practice.

### Scraping checkout — confirmed dead end (initial report was right)

The fact-check agent hunted specifically for any working 2025-2026
browser-automation booking and found **none**:

- 12 sources checked. Only one open-source project (May 2026) goes past
  search into a real airline form (Ryanair group-sales) —
  and it **explicitly stops at payment**, leaving the purchase to the human.
- Every AI-agent framework marketing "book a flight" (Browser Use, Magnitude
  MCP, AGI Inc/MultiOn, Workflow Use) ships only search demos.
- At least one startup builds **simulated** flight booking sites for RL
  training, which suggests that real checkout is hard to automate.
- The `fast-flights` library (v3.0, June 2026) confirmed search-only;
  booking issue closed as "not planned."
- One reference in the initial report ("Nova Act flight booking", Dec 2025)
  could not be traced — no repo, no demo, no follow-up.

The blocker is **technical** (3DS/OTP + CAPTCHA at checkout, irreversible
real charge, PCI scope), not legal — no case law of airlines suing
individuals for personal-use automated booking was found. The initial
report's "legally fragile" was a hand-wave; the real wall is the payment
step, and it's solid.

---

## Corrected recommendation for this project

**Duffel is the only remaining self-serve booking API** (Amadeus is now
enterprise-only). The booking layer, if built, should use Duffel via raw
`requests`/`httpx` (not the archived SDK), behind Managed Content, with
these explicit accepted risks:

```
brief.py (current) → scoring.py picks best itinerary
  → NEW booking/duffel.py:
      1. offer_requests.create(slices=[...], passengers=[1])
      2. filter offers: infer no-basic-economy from conditions.*.allowed booleans
         (fare_brand_name is unreliable — do NOT trust it alone)
      3. select the offer matching the scorer's pick
      4. orders.create(offer_id, passengers, payment) → PNR + e-ticket
  → return PNR + booking_reference
```

**But before building, validate the blocker:** the basic-economy filtering
reliability (problem #3) is the make-or-break. Get a Duffel test token,
fetch offers for the project's actual routes (SFO/BOS/JFK), and check whether
`conditions.change_before_departure.allowed` and
`conditions.refund_before_departure.allowed` are reliably populated for
both Direct Connect and Travelport-routed airlines on those routes. If
they're null on Travelport content, the hard "no basic economy" rule
cannot be enforced via Duffel either — and the project's current
curated-sample approach (with explicit basic-economy flags) remains more
reliable than any live booking API for this specific constraint.

**Keep `fast-flights` for search/scoring** (its current role) — confirmed
search-only, no path to booking. **Do not extend it toward checkout.** The
live fetch path now uses `cloakbrowser_fetcher.py` (stealth Chromium via
Playwright) instead of `fast-flights`' default `primp` fetcher, because
Google Flights increasingly bot-blocks non-browser clients. This path is
experimental and off by default. Falls back to `primp` if cloakbrowser/
Playwright is unavailable.

**Booking-URL fallback:** since end-to-end booking is blocked, the realistic
middle ground is to score the flight and hand the user a clickable URL. This
is **already implemented** in `booking_urls.py` (`all_booking_urls(...)`) —
generates a Google Flights `?tfs=` URL (multi-city pre-filled) + airline-direct
search URLs. Wired into both `flight_tool.py` (CLI) and `app.py` (Streamlit
`st.link_button`). See `DEEPLINK_SYNTHESIS.md` for the full report.

---

## Files in this directory

- `SYNTHESIS.md` — this file: booking APIs and scraping, corrected after fact-check
- `DEEPLINK_SYNTHESIS.md` — booking-URL fallback (Google Flights `?tfs=` + airline search URLs)
