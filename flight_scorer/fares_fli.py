"""Live-fare adapter built on `fast-flights` (v3), which wraps Google Flights'
protobuf endpoint with no signup and no API key.

This adapter uses **cloakbrowser** (a stealth Chromium) via Playwright instead
of the default primp/httpx fetcher, because Google Flights increasingly
bot-blocks non-browser clients. See `cloakbrowser_fetcher.py` for the stealth
browser wrapper and `research/SYNTHESIS.md` for why stealth is
required. Falls back to primp if cloakbrowser/Playwright is unavailable, and
to sample fares if the live fetch fails entirely.

The v3 model returns rich, per-segment data (real airports, departure/arrival
datetimes, durations), which we normalize straight into the common `LegOption`
schema. Any failure (import error, network error, empty result, schema drift)
raises, and `fares.get_fares()` transparently falls back to sample fares.
"""
from __future__ import annotations

from datetime import datetime

from fares import LegOption, Segment

# Carrier-name -> IATA code, used when the result groups multiple airlines.
_NAME_TO_CODE = {
    "United": "UA", "American": "AA", "Delta": "DL", "JetBlue": "B6",
    "Alaska": "AS", "Spirit": "NK", "Frontier": "F9", "Southwest": "WN",
    "Air Canada": "AC", "Lufthansa": "LH",
}


def _code_for(name: str) -> str:
    for key, code in _NAME_TO_CODE.items():
        if key.lower() in (name or "").lower():
            return code
    return (name[:2].upper() if name else "??")


def _to_dt(sdt, fallback_date) -> datetime | None:
    """Convert a fast-flights SimpleDatetime (date=(y,m,d), time=(h,m)) to a
    naive local datetime. Returns None if the time can't be trusted (the
    unofficial parser occasionally drops the hour), so the caller can skip the
    option rather than invent a constraint-critical time."""
    date = tuple(getattr(sdt, "date", None) or fallback_date)
    time = tuple(getattr(sdt, "time", None) or ())
    if len(date) < 3 or any(x is None for x in date[:3]):
        return None
    if not time or time[0] is None:
        return None
    y, m, d = date[:3]
    hh = time[0]
    mm = time[1] if len(time) >= 2 and time[1] is not None else 0  # :00 omitted
    return datetime(y, m, d, hh, mm)


# Cap on live queries per leg to stay polite to the unofficial endpoint.
_MAX_QUERIES_PER_LEG = 6

# Google Flights' seat='economy' is the CABIN, not the fare brand: the results
# routinely mix Basic Economy and standard economy, and the v3 model exposes no
# brand field. So we CANNOT confirm a live fare is non-basic. We surface this
# loudly once rather than silently asserting basic_economy=False.
_FARE_BRAND_WARNED = False


def _warn_fare_brand_once() -> None:
    global _FARE_BRAND_WARNED
    if not _FARE_BRAND_WARNED:
        print("[fares_fli] WARNING: live Google Flights 'economy' results do not "
              "expose the fare brand, so the no-basic-economy constraint cannot be "
              "verified on live fares (marked 'fare brand unverified').")
        _FARE_BRAND_WARNED = True


def fetch(brief) -> dict[int, list[LegOption]]:
    """Query the live source for every allowed (origin, dest) pair per leg and
    merge the results. Raises on any failure so the caller can fall back.
    Returns {leg_index: [LegOption, ...]}."""
    from fast_flights import FlightQuery, Passengers, create_query
    from fast_flights.parser import parse
    from cloakbrowser_fetcher import fetch_flights_html_stealth

    legs: dict[int, list[LegOption]] = {}

    for lc in brief.legs:
        ref = lc.depart_not_before or lc.arrive_not_after
        date_str = ref.strftime("%Y-%m-%d")
        fallback_date = (ref.year, ref.month, ref.day)

        # Explore the brief's accepted alternates (e.g. OAK/SJC for leg 1,
        # JFK/LGA/EWR for legs 2 & 3), not just the first airport.
        pairs = [(o, d) for o in lc.origin_airports for d in lc.dest_airports]
        pairs = pairs[:_MAX_QUERIES_PER_LEG]

        options: list[LegOption] = []
        seen: set[tuple] = set()
        for origin, dest in pairs:
            query = create_query(
                flights=[FlightQuery(date=date_str, from_airport=origin,
                                     to_airport=dest, max_stops=1)],
                trip="one-way",
                seat="economy",
                passengers=Passengers(adults=brief.passengers),
            )
            # Use the query URL to fetch via cloakbrowser (stealth Chromium),
            # which renders the JS app and returns fully-rendered HTML. This
            # replaces the primp-based default fetcher that gets bot-blocked.
            try:
                html = fetch_flights_html_stealth(query.url())
                result = parse(html)
            except Exception:
                continue  # one airport pair failing must not sink the whole leg

            for f in result:
                price = getattr(f, "price", None)
                segs_raw = getattr(f, "flights", None) or []
                if not price or price <= 0 or not segs_raw:
                    continue  # skip price-on-request / malformed rows

                airlines = getattr(f, "airlines", None) or []
                # `type`/`airlines` are airline-NAME tokens, not IATA codes.
                # Always normalize to a 2-letter code; keep the full name too.
                name = ", ".join(airlines) if airlines else "Unknown"
                code = _code_for(airlines[0]) if airlines else "??"

                segments: list[Segment] = []
                bad = False
                for s in segs_raw:
                    dep = _to_dt(s.departure, fallback_date)
                    arr = _to_dt(s.arrival, fallback_date)
                    if dep is None or arr is None:
                        bad = True
                        break
                    dur = getattr(s, "duration", None)  # library minutes (tz-safe)
                    dur = int(dur) if isinstance(dur, (int, float)) and dur > 0 else None
                    segments.append(Segment(
                        carrier=code,
                        carrier_name=name,
                        flight_no=f"{code} (live)",
                        dep_airport=getattr(s.from_airport, "code", origin),
                        dep_time=dep,
                        arr_airport=getattr(s.to_airport, "code", dest),
                        arr_time=arr,
                        cabin="Economy",
                        # Fare brand is NOT verifiable on live economy results.
                        basic_economy=None,
                        duration_minutes=dur,
                    ))
                if bad:
                    continue  # skip rows with an unparseable (untrustworthy) time
                if not segments:
                    continue
                # De-dupe identical rows returned across overlapping queries.
                key = (round(float(price), 2),
                       tuple((s.dep_airport, s.dep_time, s.arr_airport, s.arr_time)
                             for s in segments))
                if key in seen:
                    continue
                seen.add(key)
                options.append(LegOption(lc.index, float(price), tuple(segments)))

        if not options:
            raise RuntimeError(f"live source returned no usable options for leg {lc.index}")
        _warn_fare_brand_once()
        legs[lc.index] = options

    return legs
