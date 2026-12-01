"""Generic synthetic fare generator -- proves the scorer is reusable.

`fares_sample.py` hand-codes fares for ONE brief (SFO -> BOS -> NYC). This
module instead *generates* believable fares for ANY origin/dest/date that a
`Brief` asks for, returning the SAME normalized shape as `fares_sample.fetch()`:

    {leg_index: [LegOption, ...]}

How it stays realistic and reusable:
  * a small airport-coordinate table -> haversine distance -> a believable
    block time and price band (longer = slower + pricier);
  * for every leg it emits a spread of nonstop options whose departures are
    spaced across that leg's *allowed* time window, plus a 1-stop-via-hub
    option, so the scorer has a real nonstop-vs-connection choice;
  * it deliberately plants edge cases -- a pre-07:00 departure, a basic-economy
    fare, a too-short-layover connection, and (on long legs) an overnight
    red-eye -- so the hard filter and the dollar scorer visibly bite;
  * everything is deterministic per `seed`;
  * times are timezone-correct: durations are TRUE elapsed minutes (computed
    from each airport's IANA tz, reusing `fares.airport_tz`), never a naive
    across-tz clock subtraction;
  * unknown airports degrade gracefully -- a distance/timezone estimate plus a
    visible "[est.]" label on the cabin -- and never crash.

It is intentionally brief-agnostic: it reads dates and time windows straight
off each `LegConstraint`, exactly as `scoring.py` does.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta

from fares import LegOption, Segment, airport_tz

# --- Airport coordinates (lat, lon). Aligned with fares.py's tz table so tz is
# known for these; any airport NOT here is handled via a graceful estimate. ---
_COORDS: dict[str, tuple[float, float]] = {
    # Pacific
    "SFO": (37.62, -122.38), "OAK": (37.71, -122.22), "SJC": (37.36, -121.93),
    "LAX": (33.94, -118.41), "SEA": (47.45, -122.31), "SAN": (32.73, -117.19),
    "PDX": (45.59, -122.60), "LAS": (36.08, -115.15),
    # Mountain
    "DEN": (39.86, -104.67), "SLC": (40.79, -111.98), "PHX": (33.43, -112.01),
    # Central
    "ORD": (41.98, -87.90), "MDW": (41.79, -87.75), "DFW": (32.90, -97.04),
    "IAH": (29.99, -95.34), "MSP": (44.88, -93.22), "STL": (38.75, -90.37),
    "MCI": (39.30, -94.71), "AUS": (30.19, -97.67), "MSY": (29.99, -90.26),
    "BNA": (36.12, -86.68),
    # Eastern
    "BOS": (42.36, -71.01), "JFK": (40.64, -73.78), "LGA": (40.78, -73.87),
    "EWR": (40.69, -74.17), "DCA": (38.85, -77.04), "IAD": (38.95, -77.46),
    "ATL": (33.64, -84.43), "CLT": (35.21, -80.94), "MIA": (25.79, -80.29),
    "FLL": (26.07, -80.15), "PHL": (39.87, -75.24), "DTW": (42.21, -83.35),
    "PIT": (40.49, -80.23), "MCO": (28.43, -81.31), "TPA": (27.98, -82.53),
    "RDU": (35.88, -78.79),
}

# Connecting hubs the generator may route a 1-stop through.
_HUBS: tuple[str, ...] = ("ORD", "DEN", "ATL", "DFW", "CLT", "IAH", "MSP", "PHX")

# Carrier pool. United (UA) is in the brief's loyalty set, so include it so the
# loyalty credit can show up; others let the scorer differentiate.
_CARRIERS: tuple[tuple[str, str], ...] = (
    ("UA", "United"), ("AA", "American"), ("DL", "Delta"),
    ("B6", "JetBlue"), ("AS", "Alaska"), ("WN", "Southwest"),
)

# When an airport is unknown we still want a sane trip: assume a medium haul.
_DEFAULT_UNKNOWN_KM = 1800.0


# --- Geometry / estimates ---------------------------------------------------
def _haversine_km(a: str, b: str) -> tuple[float, bool]:
    """Great-circle km between two airports. Returns (km, estimated?). If either
    airport is unknown, returns a default medium-haul estimate flagged True."""
    pa, pb = _COORDS.get(a.upper()), _COORDS.get(b.upper())
    if pa is None or pb is None:
        return _DEFAULT_UNKNOWN_KM, True
    lat1, lon1 = math.radians(pa[0]), math.radians(pa[1])
    lat2, lon2 = math.radians(pb[0]), math.radians(pb[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h)), False


def _block_minutes(km: float) -> int:
    """Believable gate-to-gate air time: ~30 min taxi/climb/descent overhead
    plus cruise at ~800 km/h. (Transcon ~4300km -> ~5h45m.)"""
    return int(round(33 + km / 13.3))


def _price_band(km: float, rng: random.Random, factor: float = 1.0) -> float:
    """A believable economy price for a haul of `km`, with deterministic jitter.
    `factor` < 1 makes connections/basic cheaper than the nonstop band."""
    base = 72.0 + km * 0.094
    jitter = rng.uniform(-0.07, 0.13) * base
    return round((base + jitter) * factor, 0)


# --- Timezone-correct arithmetic (forward + backward) -----------------------
def _add_real(dep_apt: str, dep_local: datetime, arr_apt: str, minutes: int) -> datetime:
    """Naive-local arrival at `arr_apt` after `minutes` of REAL elapsed time from
    `dep_local` at `dep_apt`. Falls back to a naive add if a tz is unknown."""
    dz, az = airport_tz(dep_apt), airport_tz(arr_apt)
    if dz is None or az is None:
        return dep_local + timedelta(minutes=minutes)
    aware = dep_local.replace(tzinfo=dz) + timedelta(minutes=minutes)
    return aware.astimezone(az).replace(tzinfo=None)


def _sub_real(arr_apt: str, arr_local: datetime, dep_apt: str, minutes: int) -> datetime:
    """Latest naive-local departure at `dep_apt` that arrives `arr_local` at
    `arr_apt` after `minutes` of REAL elapsed time. Inverse of `_add_real`."""
    dz, az = airport_tz(dep_apt), airport_tz(arr_apt)
    if dz is None or az is None:
        return arr_local - timedelta(minutes=minutes)
    aware = arr_local.replace(tzinfo=az) - timedelta(minutes=minutes)
    return aware.astimezone(dz).replace(tzinfo=None)


# --- Brief introspection ----------------------------------------------------
_DEFAULT_DATE = date(2026, 7, 1)


def _leg_date(lc) -> date:
    if lc.depart_not_before is not None:
        return lc.depart_not_before.date()
    if lc.arrive_not_after is not None:
        return lc.arrive_not_after.date()
    return _DEFAULT_DATE


def _origins(lc) -> tuple[str, str | None]:
    """(preferred_origin, alt_origin_or_None)."""
    pref = lc.convenience_preferred[0] if lc.convenience_preferred else lc.origin_airports[0]
    alt = next((a for a in lc.origin_airports if a != pref), None)
    return pref, alt


def _pick_hub(origin: str, dest: str) -> str | None:
    """Hub (not origin/dest) that minimizes the via-hub detour distance."""
    cands = [h for h in _HUBS if h.upper() not in (origin.upper(), dest.upper())]
    if not cands:
        return None
    return min(cands, key=lambda h: _haversine_km(origin, h)[0] + _haversine_km(h, dest)[0])


def _flight_no(carrier: str, rng: random.Random) -> str:
    return f"{carrier} {rng.randint(100, 2999)}"


def _cabin(basic: bool, estimated: bool) -> str:
    name = "Basic Economy" if basic else "Economy (Main)"
    return name + " [est.]" if estimated else name


# --- Segment / option builders ---------------------------------------------
def _nonstop(lc, origin: str, dest: str, dep_local: datetime, price: float,
             carrier: str, name: str, rng: random.Random, basic: bool = False) -> LegOption:
    km, est = _haversine_km(origin, dest)
    block = _block_minutes(km)
    arr_local = _add_real(origin, dep_local, dest, block)
    seg = Segment(
        carrier=carrier, carrier_name=name, flight_no=_flight_no(carrier, rng),
        dep_airport=origin, dep_time=dep_local, arr_airport=dest, arr_time=arr_local,
        cabin=_cabin(basic, est), basic_economy=basic, duration_minutes=block,
    )
    return LegOption(lc.index, price, (seg,))


def _onestop(lc, origin: str, dest: str, dep_local: datetime, price: float,
             carrier: str, name: str, hub: str, layover_min: int,
             rng: random.Random) -> LegOption:
    km1, est1 = _haversine_km(origin, hub)
    km2, est2 = _haversine_km(hub, dest)
    est = est1 or est2
    b1, b2 = _block_minutes(km1), _block_minutes(km2)
    arr1 = _add_real(origin, dep_local, hub, b1)
    dep2 = arr1 + timedelta(minutes=layover_min)   # same airport/tz -> naive add exact
    arr2 = _add_real(hub, dep2, dest, b2)
    s1 = Segment(carrier, name, _flight_no(carrier, rng), origin, dep_local,
                 hub, arr1, _cabin(False, est), basic_economy=False, duration_minutes=b1)
    s2 = Segment(carrier, name, _flight_no(carrier, rng), hub, dep2,
                 dest, arr2, _cabin(False, est), basic_economy=False, duration_minutes=b2)
    return LegOption(lc.index, price, (s1, s2))


def _spread(start: datetime, end: datetime, n: int) -> list[datetime]:
    """`n` departure times spaced across [start, end] (inclusive)."""
    if end <= start:
        return [start]
    if n == 1:
        return [start + (end - start) / 2]
    step = (end - start) / (n - 1)
    return [start + step * i for i in range(n)]


def _build_leg(lc, brief, rng: random.Random) -> list[LegOption]:
    leg_date = _leg_date(lc)
    pref_origin, alt_origin = _origins(lc)
    dest = lc.dest_airports[0]
    alt_dest = next((d for d in lc.dest_airports if d != dest), None)

    km, _est = _haversine_km(pref_origin, dest)
    block = _block_minutes(km)
    long_haul = km >= 2500

    # Feasible nonstop departure window in LOCAL time at the origin.
    if lc.depart_not_before is not None:
        earliest = lc.depart_not_before
    else:
        earliest = datetime.combine(leg_date, time(6, 0))
    if lc.arrive_not_after is not None:
        # back off real block time + a 25-min buffer so good options land safely.
        latest = _sub_real(dest, lc.arrive_not_after, pref_origin, block + 25)
    else:
        latest = datetime.combine(leg_date, time(21, 0))

    # Confine the "good" nonstops to civilized hours within the window.
    good_start = max(earliest, datetime.combine(leg_date, time(7, 30)))
    good_end = min(latest, datetime.combine(leg_date, time(20, 0)))
    if good_end <= good_start:
        good_start, good_end = earliest, latest

    opts: list[LegOption] = []

    # --- 2-3 good nonstops, departures spread across the allowed window ---
    times = _spread(good_start, good_end, 3)
    for i, dt in enumerate(times):
        carrier, name = _CARRIERS[i % len(_CARRIERS)]
        # UA first so the loyalty credit is exercised on a winning option.
        if i == 0:
            carrier, name = "UA", "United"
        price = _price_band(km, rng)
        use_dest = alt_dest if (alt_dest and i == len(times) - 1) else dest
        opts.append(_nonstop(lc, pref_origin, use_dest, dt, price, carrier, name, rng))

    # --- planted pre-07:00 departure (cheap-but-early), only if window allows ---
    if earliest <= datetime.combine(leg_date, time(6, 30)):
        dep = datetime.combine(leg_date, time(6, 15))
        if dep <= latest:
            opts.append(_nonstop(lc, pref_origin, dest, dep,
                                 _price_band(km, rng, factor=0.9), "AA", "American", rng))

    # --- planted basic-economy nonstop (hard filter should drop it) ---
    be_dep = _spread(good_start, good_end, 1)[0]
    opts.append(_nonstop(lc, pref_origin, dest, be_dep,
                         _price_band(km, rng, factor=0.78), "B6", "JetBlue", rng, basic=True))

    # --- alternate-origin nonstop (convenience penalty unless it clearly wins) ---
    if alt_origin is not None:
        akm, _ = _haversine_km(alt_origin, dest)
        a_latest = (_sub_real(dest, lc.arrive_not_after, alt_origin, _block_minutes(akm) + 25)
                    if lc.arrive_not_after is not None
                    else datetime.combine(leg_date, time(21, 0)))
        a_start = max(earliest, datetime.combine(leg_date, time(8, 0)))
        a_dep = _spread(a_start, min(a_latest, datetime.combine(leg_date, time(19, 0))), 1)[0]
        opts.append(_nonstop(lc, alt_origin, dest, a_dep,
                             _price_band(akm, rng, factor=0.95), "WN", "Southwest", rng))

    # --- 1-stop via hub: one valid (mid-window layover), one too-short (filtered) ---
    hub = _pick_hub(pref_origin, dest)
    if hub is not None:
        valid_lay = (brief.min_layover_minutes + brief.max_layover_minutes) // 2
        # Depart early enough that connection still lands within the window.
        conn_dep = max(earliest, datetime.combine(leg_date, time(7, 0)))
        opts.append(_onestop(lc, pref_origin, dest, conn_dep,
                             _price_band(km, rng, factor=0.82), "UA", "United",
                             hub, valid_lay, rng))
        # too-short layover -> dropped by the min-layover hard rule.
        short_lay = max(15, brief.min_layover_minutes - 20)
        opts.append(_onestop(lc, pref_origin, dest,
                             conn_dep + timedelta(minutes=90),
                             _price_band(km, rng, factor=0.79), "DL", "Delta",
                             hub, short_lay, rng))

    # --- planted red-eye on long legs (overnight; usually trips a hard rule) ---
    if long_haul and not lc.arrive_same_day:
        re_dep = datetime.combine(leg_date, time(22, 15))
        opts.append(_nonstop(lc, pref_origin, dest, re_dep,
                             _price_band(km, rng, factor=0.85), "UA", "United", rng))

    return opts


# --- Public API -------------------------------------------------------------
def generate(brief, seed: int = 0) -> dict[int, list[LegOption]]:
    """Return {leg_index: [LegOption, ...]} of synthetic-but-believable fares for
    every leg in `brief`. Same shape as `fares_sample.fetch()`; deterministic per
    `seed`; works for any origin/dest/date (unknown airports are estimated)."""
    legs: dict[int, list[LegOption]] = {}
    for lc in brief.legs:
        # Per-leg RNG keyed by (seed, leg index) so each leg is independent yet
        # the whole result is reproducible.
        rng = random.Random((seed << 8) ^ (lc.index * 0x9E3779B1))
        legs[lc.index] = _build_leg(lc, brief, rng)
    return legs


# Adapter-style alias so callers can treat this like fares_sample.
def fetch(brief, seed: int = 0) -> dict[int, list[LegOption]]:
    return generate(brief, seed=seed)
