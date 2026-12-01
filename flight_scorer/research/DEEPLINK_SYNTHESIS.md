# Booking URL / Deeplink Research (June 2026)

Three parallel agents researched whether a Python flight scorer can generate
a clickable booking URL — the realistic fallback since end-to-end API booking
is blocked (see `SYNTHESIS.md`). This is the consolidated report.

---

## Bottom line

**Yes — you can generate a booking-ready URL, but it lands on a search-prefilled
page, not on a specific flight ready to purchase.** The user does one final
click to select the scored flight. That gap is structural (airlines
deliberately don't expose flight-level deep links) and won't close.

Three working paths, in order of effort vs. payoff:

### Path 1 — Google Flights `?tfs=` URL (zero new deps, ready today)

The scorer already depends on `fast-flights`, which exposes `create_query(...).url()`
— a public method that returns a `https://www.google.com/travel/flights/search?tfs=...`
URL with the full itinerary pre-filled. **Multi-city is verified working live:**
SFO→BOS (Jul 13), BOS→JFK (Jul 15), JFK→SFO (Jul 17) opens in Multi-city mode
with all three legs populated.

```python
from fast_flights import create_query, FlightQuery, Passengers

def booking_url(itinerary):
    flights = [
        FlightQuery(date=leg.date, from_airport=leg.origin, to_airport=leg.dest)
        for leg in itinerary.legs
    ]
    trip = "multi-city" if len(flights) > 2 else ("round-trip" if len(flights) == 2 else "one-way")
    q = create_query(
        flights=flights, seat="economy", trip=trip,
        passengers=Passengers(adults=itinerary.adults),
        language="en-US", currency="USD",
    )
    return q.url()
```

**Limitation:** the user lands on Google Flights search results, not on a
specific flight. They click the scored itinerary, Google redirects to the
airline/OTA. No way to pre-select a specific flight number or fare via URL
params — that requires the JS app + a session token from Google's
`GetShoppingResults` internal API.

### Path 2 — Airline-direct search URLs (one URL per carrier)

Every major US carrier accepts URL params that pre-fill a search (origin,
dest, date, passengers, cabin). The user lands on the airline's own results
page. **No carrier exposes a URL that lands on a specific flight + fare ready
to book** — selecting a flight is an in-SPA click producing an ephemeral
session token, not a shareable URL. This is by design (airlines refuse
third-party intermediation).

| Airline | URL format | Multi-city? | Verified? |
|---|---|---|---|
| **United** | `united.com/en/us/fsr/choose-flights?f=SFO&t=BOS&d=2026-07-13&...` | Yes (`tt=2`, diff param layout) | Via 3rd-party verified browser skill |
| **Southwest** | `southwest.com/air/booking/select.html?departureAirport=SFO&arrivalAirport=BOS&departureDate=...` | N/A — emit 3 one-ways | Fetch returned "Select Flights" page |
| American | `aa.com/booking/flights/search?originAirportCode=...` | Likely `tripType=multiCity` | 404 — path unstable |
| Delta | `delta.com/flight-search/flightSearch?originAirportCode=...` | `searchType=multitrip` | Site in maintenance |
| JetBlue | `jetblue.com/booking/flights?from=...&to=...&depart=...` | Likely `tripType=multiCity` | Anti-bot blocked |
| Alaska | `alaskaair.com/search/results?A=...&B=...&D=...` | Unknown | 406 |

**Caveat:** these are reverse-engineered, not documented. Airlines rotate them.
Generate the URL strings and hand them to the user's real browser — do NOT
fetch/validate server-side with plain `requests` (Akamai/anti-bot returns
empty pages to non-browser clients, giving false negatives). **Server-side
verification IS possible via `cloakbrowser_fetcher.verify_url()`** (stealth
Chromium), which is how the United and Southwest patterns were confirmed —
it fetches the URL with a real stealth browser and checks the page title for
anti-bot challenges.

### Path 3 — Kiwi Tequila API (returns deeplinks to kiwi.com checkout)

The only search API that returns a direct booking deeplink in its response
(`booking_token` + `deeplink` → kiwi.com checkout page with the itinerary
pre-loaded). Self-service portal at `tequila.kiwi.com` — solo dev can get an
API key today. Supports multi-city and virtual interlining.

**Limitation:** the deeplink goes to kiwi.com, not the airline. The
`booking_token` is session-bound (expires in ~30–60 min). Kiwi's access
program has been repeatedly closed/reopened — verify current status before
investing. Also, Kiwi as merchant of record means the user is booking through
Kiwi, not the airline directly.

### What does NOT work for deeplinks

| Source | Why not |
|---|---|
| Duffel Offers API | No deeplink field in the response — only an offer ID for programmatic `orders.create`. The separate "Duffel Links" product (hosted booking page) exists but appears enterprise-gated. |
| Amadeus Flight Offers Search | No deeplink field — only structured flight data. Also decommissioning July 2026. |
| `fast-flights` native scraper | No URL field in the result (issue #57 closed "not planned"). The `Flights` dataclass has only price/airlines/segments/carbon. |
| ITA Matrix | No public API. "Open booking" links are generated client-side in a JS app. Dead end for programmatic use. |
| Skyscanner Live Prices | Does return `deepLink` per itinerary, but the Python SDK was archived Jan 2026, access requires partner program approval, and deeplinks are session-bound (expire). |
| SearchApi (Google Flights scraper) | Does return `booking_options` + `departure_token`, but it's a paid third-party scraper ($40/mo). Viable but adds a dependency and cost for what Path 1 gives for free. |

---

## Recommendation for this project

**Ship Path 1 (Google Flights `?tfs=` URL) first — it's zero new deps and
already verified working.** **Already implemented** in `booking_urls.py`
(`all_booking_urls(...)`), wired into both `flight_tool.py` (CLI prints links
after the recommendation) and `app.py` (Streamlit `st.link_button` in the
Recommended tab). After the scorer picks the best itinerary, generate the
`tfs=` URL and present it as a "Book this trip" button. The user lands on
Google Flights with all three legs pre-filled, clicks the scored flight, and
Google redirects them to the airline/OTA to complete checkout.

**Add Path 2 (airline-direct URLs) as a secondary "Book on [airline]" option**
for the specific carrier the scorer picked (e.g., if the pick is United,
generate the `united.com/en/us/fsr/choose-flights?...` URL). This sends the
user straight to the airline, bypassing Google/OTA intermediaries. United and
Southwest are safe to ship today; the others need browser verification first.

**Skip Path 3 (Kiwi) unless you need virtual interlining** (itineraries
combining non-partner airlines that no single carrier sells). The
session-bound token and Kiwi-as-merchant model add complexity and risk that
Paths 1–2 avoid.

**The honest gap:** no path lands the user on "this exact flight, this exact
fare, ready to book." Every path requires one final click to select the
scored flight from a search results page. That gap is permanent by design —
airlines don't expose flight-level deep links because it would enable exactly
the third-party booking intermediation they refuse. The scorer's job is to
pick the right flight; the user's job is to click it and pay.