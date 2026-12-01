"""Booking URL generator — turns a scored itinerary into clickable booking links.

Automated end-to-end API booking is not built (see research/SYNTHESIS.md), so
the flow is: score the flight, then hand the user a link to book it. This module
produces those links from the common Itinerary/LegOption schema, with no new
dependencies (reuses the vendored fast_flights for the Google Flights tfs= URL).

Three link types, best-first:
  0. Per-offer DIRECT URL — the exact scored flight's `booking_url`, when the
     fare source attached one (the LetsFG source does; sample/synthetic/Google
     don't). This is the only type that lands on a specific flight. Harvested by
     `direct_offer_urls()`.
  1. Google Flights tfs= URL — multi-city search pre-filled, verified working.
     The user lands on Google Flights with all legs populated, clicks the
     scored flight, Google redirects to the airline/OTA.
  2. Airline-direct search URLs — one per carrier on the itinerary, pre-fills
     the airline's own search page. United and Southwest are verified; the
     rest are best-effort community-documented patterns (see
     research/DEEPLINK_SYNTHESIS.md).

Limitation: the SEARCH URLs (types 1–2) don't land on a specific flight/fare
ready to book — the user does one final click to select the scored flight from a
search results page. That gap is permanent by design for airline/Google links
(carriers don't expose flight-level deep links); the type-0 per-offer URL is the
only way around it, and only when the fare source provides one.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from fares import Itinerary


def google_flights_url(itinerary: Itinerary, seat: str = "economy",
                       passengers: int = 1, language: str = "en-US",
                       currency: str = "USD") -> str:
    """Generate a Google Flights ?tfs= URL with the full itinerary pre-filled.

    Uses fast_flights.create_query(...).url() — the same vendored library the
    live fetcher uses, so zero new deps. Multi-city is verified working live:
    SFO→BOS→JFK→SFO opens in Multi-city mode with all three legs populated.
    Returns "" when fast-flights is not installed (it is an optional dependency).
    """
    try:
        from fast_flights import FlightQuery, Passengers, create_query
    except ImportError:
        return ""

    flights = [
        FlightQuery(
            date=o.dep_time.strftime("%Y-%m-%d"),
            from_airport=o.origin,
            to_airport=o.dest,
        )
        for o in itinerary.options
    ]
    trip = "multi-city" if len(flights) > 2 else ("round-trip" if len(flights) == 2 else "one-way")
    q = create_query(
        flights=flights,
        seat=seat,
        trip=trip,
        passengers=Passengers(adults=passengers),
        language=language,
        currency=currency,
    )
    return q.url()


# --- Airline-direct URL patterns -------------------------------------------
# Each generator takes (origin, dest, dep_date, passengers) and returns a URL
# that pre-fills the airline's own search page. Patterns are reverse-engineered
# (not official), see research/DEEPLINK_SYNTHESIS.md for verification status.

def _united_url(origin: str, dest: str, dep_date: date, passengers: int) -> str:
    return (
        f"https://www.united.com/en/us/fsr/choose-flights"
        f"?f={origin}&t={dest}&d={dep_date.isoformat()}"
        f"&tt=0&sc=7&px={passengers}&taxng=1&clm=7&st=bestmatches&newDateOverride=true"
    )


def _southwest_url(origin: str, dest: str, dep_date: date, passengers: int) -> str:
    return (
        f"https://www.southwest.com/air/booking/select.html"
        f"?int=HOMEQBOMAIR&adultPassengersCount={passengers}"
        f"&departureDate={dep_date.isoformat()}"
        f"&departureAirport={origin}&arrivalAirport={dest}"
        f"&returnDate=&fareType=WGA"
    )


def _american_url(origin: str, dest: str, dep_date: date, passengers: int) -> str:
    return (
        f"https://www.aa.com/booking/flights/search"
        f"?originAirportCode={origin}&destinationAirportCode={dest}"
        f"&departureDate={dep_date.isoformat()}"
        f"&adults={passengers}&tripType=oneWay"
    )


def _delta_url(origin: str, dest: str, dep_date: date, passengers: int) -> str:
    return (
        f"https://www.delta.com/flight-search/flightSearch"
        f"?searchType=oneway&originAirportCode={origin}&destinationAirportCode={dest}"
        f"&departureDate={dep_date.isoformat()}"
        f"&adultPassengerCount={passengers}"
    )


def _jetblue_url(origin: str, dest: str, dep_date: date, passengers: int) -> str:
    return (
        f"https://www.jetblue.com/booking/flights"
        f"?from={origin}&to={dest}&depart={dep_date.isoformat()}"
        f"&adults={passengers}&tripType=oneWay"
    )


def _alaska_url(origin: str, dest: str, dep_date: date, passengers: int) -> str:
    return (
        f"https://www.alaskaair.com/search/results"
        f"?A={origin}&B={dest}&D={dep_date.isoformat()}"
        f"&RT=N&AC={passengers}"
    )


# IATA code → airline URL generator. The scorer normalizes carriers to IATA
# codes; this maps them to the airline-direct URL builder. Airlines not in
# this map fall back to the Google Flights URL only.
_AIRLINE_URL_BUILDERS: dict[str, callable] = {
    "UA": _united_url,
    "AA": _american_url,
    "DL": _delta_url,
    "B6": _jetblue_url,
    "AS": _alaska_url,
    "WN": _southwest_url,
}

_AIRLINE_NAMES: dict[str, str] = {
    "UA": "United", "AA": "American", "DL": "Delta",
    "B6": "JetBlue", "AS": "Alaska", "WN": "Southwest",
}


def airline_direct_urls(itinerary: Itinerary, passengers: int = 1) -> list[dict[str, str]]:
    """Generate airline-direct search URLs for each carrier on the itinerary.

    Returns a list of {carrier, airline_name, url} dicts, one per unique
    carrier. Each URL pre-fills the airline's own search page with the first
    leg's origin/dest/date (airline sites don't support multi-city in a single
    URL reliably — the user would search each leg separately on the airline
    site). For multi-city trips, the Google Flights URL is the better
    single-click option.

    URLs are reverse-engineered, not official. United and Southwest are
    verified working; the rest are best-effort and may break on airline
    redesigns. The caller should present these as "Book on [airline]" links
    alongside the Google Flights URL.
    """
    first_leg = itinerary.options[0]
    dep_date = first_leg.dep_time.date()
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for carrier in sorted(itinerary.carrier_set):
        builder = _AIRLINE_URL_BUILDERS.get(carrier)
        if builder is None or carrier in seen:
            continue
        seen.add(carrier)
        try:
            url = builder(first_leg.origin, first_leg.dest, dep_date, passengers)
        except Exception:
            continue
        out.append({
            "carrier": carrier,
            "airline_name": _AIRLINE_NAMES.get(carrier, carrier),
            "url": url,
        })
    return out


def direct_offer_urls(itinerary: Itinerary) -> list[dict[str, str]]:
    """Per-leg DIRECT booking URLs harvested from each chosen LegOption, when the
    fare source attached one.

    The LetsFG API returns a ``booking_url`` per offer that points straight at
    the airline/OTA for that specific scored option -- unlike the Google-Flights
    and airline-search links below, which land on a pre-filled *search* page the
    user must still pick from. So when these are present they are the best links.

    Returns a list of {leg_index, route, url} dicts (one per leg that carried a
    URL). Empty for sources that don't provide per-offer URLs (sample /
    synthetic / Google Flights) -- callers then fall back to the search links.
    """
    out: list[dict[str, str]] = []
    for o in itinerary.options:
        url = getattr(o, "booking_url", None)
        if not url:
            continue
        out.append({
            "leg_index": str(o.leg_index),
            "route": f"{o.origin}->{o.dest}",
            "url": url,
        })
    return out


def all_booking_urls(itinerary: Itinerary, passengers: int = 1,
                     seat: str = "economy") -> dict[str, Any]:
    """Generate all available booking URLs for an itinerary.

    Returns:
        {
            "direct_offers": [              # per-leg direct links (LetsFG only)
                {"leg_index": "1", "route": "SFO->BOS", "url": "https://..."},
                ...                         # empty for sample/synthetic/Google
            ],
            "google_flights": str,          # multi-city pre-filled URL
            "airline_direct": [             # one per carrier on the itinerary
                {"carrier": "UA", "airline_name": "United", "url": "https://..."},
                ...
            ],
        }
    When ``direct_offers`` is non-empty (LetsFG source) those are the precise
    "book this exact flight" links. Otherwise the Google Flights URL is the
    primary "Book this trip" link (multi-city in one click) and the
    airline-direct URLs are secondary "Book on [airline]" options.
    """
    return {
        "direct_offers": direct_offer_urls(itinerary),
        "google_flights": google_flights_url(itinerary, seat=seat, passengers=passengers),
        "airline_direct": airline_direct_urls(itinerary, passengers=passengers),
    }