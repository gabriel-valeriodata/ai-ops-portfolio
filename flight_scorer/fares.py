"""Common, normalized flight schema + the fare-source adapter.

The rest of the tool only ever sees this schema, regardless of whether the
data came from the curated sample fares (`fares_sample`, the default) or the
experimental live source (`fares_fli`, opt-in via --live). `get_fares()` is the
single entry point: it defaults to sample and, when asked for live, transparently
falls back on failure — always reporting which source was used.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Make the vendored fast-flights install importable with zero setup, so the
# experimental `--live` source works with no venv / pip.
_LIBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_libs")
if os.path.isdir(_LIBS) and _LIBS not in sys.path:
    sys.path.insert(0, _LIBS)


# --- Timezone handling ------------------------------------------------------
# Stored datetimes are NAIVE LOCAL wall-clock (correct for display and for the
# hard-constraint comparisons, which are all stated in local time). Elapsed
# travel time, however, must NOT be a naive subtraction across time zones, so we
# attach an IANA tz per airport and compute real durations from UTC-normalized
# deltas. Covers the brief's airports plus common US connection hubs.
_AIRPORT_TZ: dict[str, str] = {
    # Pacific
    "SFO": "America/Los_Angeles", "OAK": "America/Los_Angeles",
    "SJC": "America/Los_Angeles", "LAX": "America/Los_Angeles",
    "SEA": "America/Los_Angeles", "SAN": "America/Los_Angeles",
    "PDX": "America/Los_Angeles", "LAS": "America/Los_Angeles",
    # Mountain
    "DEN": "America/Denver", "SLC": "America/Denver",
    "PHX": "America/Phoenix",
    # Central
    "ORD": "America/Chicago", "MDW": "America/Chicago",
    "DFW": "America/Chicago", "IAH": "America/Chicago",
    "MSP": "America/Chicago", "STL": "America/Chicago",
    "MCI": "America/Chicago", "AUS": "America/Chicago",
    "MSY": "America/Chicago", "BNA": "America/Chicago",
    # Eastern
    "BOS": "America/New_York", "JFK": "America/New_York",
    "LGA": "America/New_York", "EWR": "America/New_York",
    "DCA": "America/New_York", "IAD": "America/New_York",
    "ATL": "America/New_York", "CLT": "America/New_York",
    "MIA": "America/New_York", "FLL": "America/New_York",
    "PHL": "America/New_York", "DTW": "America/New_York",
    "PIT": "America/New_York", "MCO": "America/New_York",
    "TPA": "America/New_York", "RDU": "America/New_York",
}


def airport_tz(code: str) -> ZoneInfo | None:
    name = _AIRPORT_TZ.get((code or "").upper())
    return ZoneInfo(name) if name else None


def real_duration_minutes(dep_apt: str, dep: datetime,
                          arr_apt: str, arr: datetime) -> int | None:
    """True elapsed minutes between two naive-local times at two airports,
    using each airport's tz. Returns None if either tz is unknown (caller then
    falls back to a provided duration or a naive delta)."""
    dz, az = airport_tz(dep_apt), airport_tz(arr_apt)
    if dz is None or az is None:
        return None
    aware_dep = dep.replace(tzinfo=dz)
    aware_arr = arr.replace(tzinfo=az)
    return int((aware_arr - aware_dep).total_seconds() // 60)


# --- Normalized schema ------------------------------------------------------
@dataclass(frozen=True)
class Segment:
    carrier: str          # IATA code, e.g. "UA"
    carrier_name: str     # e.g. "United"
    flight_no: str        # e.g. "UA 432"
    dep_airport: str
    dep_time: datetime    # NAIVE LOCAL wall-clock at dep_airport
    arr_airport: str
    arr_time: datetime    # NAIVE LOCAL wall-clock at arr_airport
    cabin: str            # e.g. "Main Cabin", "Economy"
    # True = confirmed basic economy; False = confirmed NOT basic; None = the
    # source could not verify the fare brand (live Google Flights economy
    # results don't expose it). The scorer/printer treat None as "unverified".
    basic_economy: bool | None = False
    # Explicit gate-to-gate air time in minutes. Preferred over a naive
    # arr-dep subtraction (which is wrong across time zones). Set by adapters.
    duration_minutes: int | None = None

    @property
    def duration(self) -> timedelta:
        if self.duration_minutes is not None:
            return timedelta(minutes=self.duration_minutes)
        # Fallback: tz-aware real elapsed; last-resort naive delta.
        real = real_duration_minutes(
            self.dep_airport, self.dep_time, self.arr_airport, self.arr_time)
        if real is not None:
            return timedelta(minutes=real)
        return self.arr_time - self.dep_time


@dataclass(frozen=True)
class LegOption:
    """One purchasable option for one leg (may be nonstop or connecting)."""
    leg_index: int
    price: float
    segments: tuple[Segment, ...]
    # Direct booking URL for THIS specific option, when the fare source provides
    # one (the LetsFG API returns a per-offer `booking_url` straight to the
    # airline/OTA). None for sources that only support a search-prefilled link
    # (sample / synthetic / Google Flights). Consumed by booking_urls.py, which
    # prefers it over the reverse-engineered airline-search URLs when present.
    booking_url: str | None = None

    # --- derived properties (the scorer/printer read these) ---
    @property
    def origin(self) -> str:
        return self.segments[0].dep_airport

    @property
    def dest(self) -> str:
        return self.segments[-1].arr_airport

    @property
    def dep_time(self) -> datetime:
        return self.segments[0].dep_time

    @property
    def arr_time(self) -> datetime:
        return self.segments[-1].arr_time

    @property
    def stops(self) -> int:
        return len(self.segments) - 1

    @property
    def is_nonstop(self) -> bool:
        return self.stops == 0

    @property
    def fare_class(self) -> str:
        return self.segments[0].cabin

    @property
    def has_basic_economy(self) -> bool:
        """True only if a segment is CONFIRMED basic economy. Unverified
        (None) fares are not asserted basic here; see `fare_unverified`."""
        return any(s.basic_economy is True for s in self.segments)

    @property
    def fare_unverified(self) -> bool:
        """True if the source could not confirm the fare brand for any segment
        (so the no-basic-economy guarantee is best-effort, not verified)."""
        return any(s.basic_economy is None for s in self.segments)

    @property
    def carriers(self) -> tuple[str, ...]:
        return tuple(s.carrier for s in self.segments)

    @property
    def duration(self) -> timedelta:
        """Gate-to-gate travel time = sum of each segment's real air time plus
        each layover. Air time comes from per-segment durations (tz-correct);
        layovers are measured at the connection airport (single tz, so a naive
        delta is exact). This avoids the across-tz naive-subtraction bug."""
        total = timedelta()
        for s in self.segments:
            total += s.duration
        for _airport, lay in self.layovers:
            total += lay
        return total

    @property
    def layovers(self) -> list[tuple[str, timedelta]]:
        """List of (airport, layover_duration) for each connection point."""
        out: list[tuple[str, timedelta]] = []
        for prev, nxt in zip(self.segments, self.segments[1:]):
            out.append((prev.arr_airport, nxt.dep_time - prev.arr_time))
        return out

    @property
    def is_red_eye(self) -> bool:
        """A red-eye is an OVERNIGHT flight: it crosses local midnight or lands
        in the small hours (before ~06:00). A late departure that still lands
        the same evening (e.g. a short BOS->JFK hop at 20:00 landing 21:35) is
        NOT a red-eye, so it is not penalized."""
        for s in self.segments:
            crosses_midnight = s.arr_time.date() > s.dep_time.date()
            lands_small_hours = s.arr_time.hour < 6
            if crosses_midnight or lands_small_hours:
                return True
        return False


@dataclass
class Itinerary:
    """One end-to-end pick: exactly one LegOption per leg."""
    options: tuple[LegOption, ...]

    @property
    def total_price(self) -> float:
        return round(sum(o.price for o in self.options), 2)

    @property
    def total_travel_time(self) -> timedelta:
        return sum((o.duration for o in self.options), timedelta())

    @property
    def contains_red_eye(self) -> bool:
        return any(o.is_red_eye for o in self.options)

    @property
    def fare_unverified(self) -> bool:
        return any(o.fare_unverified for o in self.options)

    @property
    def connections(self) -> int:
        return sum(1 for o in self.options if not o.is_nonstop)

    @property
    def carrier_set(self) -> set[str]:
        s: set[str] = set()
        for o in self.options:
            s.update(o.carriers)
        return s


# --- Adapter ----------------------------------------------------------------
def get_fares(brief, live: bool = False, synthetic: bool = False,
              seed: int = 0, letsfg: bool = False) -> tuple[dict[int, list[LegOption]], str]:
    """Return ({leg_index: [LegOption,...]}, source_label).

    Default (live=False, synthetic=False) uses the curated, realistic sample
    fares -- the reliable basis for the recommendation.

    Pass synthetic=True to use the GENERIC synthetic generator
    (`fares_synthetic.generate`), which produces believable fares for ANY
    origin/dest/date in the brief. This demonstrates that the same hard filter
    and dollar scorer are reusable for a different brief, not hard-wired to the
    demo trip's cities. It never crashes on unknown airports.

    Default (live=False) uses the curated, realistic sample fares -- the
    reliable basis for the recommendation: prices are sane and fare
    brands (basic economy) are known, so every hard constraint is enforceable.

    Pass live=True (CLI: --live) to try the EXPERIMENTAL fast-flights / Google
    Flights source first. It needs no API key, but is known-flaky: prices can be
    unreliable and Google's economy results do NOT expose the fare brand, so the
    no-basic-economy hard constraint becomes best-effort. On any failure (import
    error, network error, empty result) it falls back to sample fares WITHOUT
    crashing. The returned label states which source was used.

    Pass letsfg=True (CLI: --letsfg) to use the LetsFG API adapter
    (`fares_letsfg`). It defaults to LetsFG's FREE, no-auth sandbox (real
    response schema, synthetic data) and swaps to the live Developer API via the
    LETSFG_SEARCH_URL / LETSFG_API_KEY env vars. Its win over the Google source
    is a real per-offer booking_url (carried on each LegOption); its one caveat
    is the same fare-brand gap -- LetsFG exposes no basic-economy field, so those
    fares are also marked unverified. Falls back to sample fares on any failure.
    """
    if synthetic:
        import fares_synthetic

        return fares_synthetic.generate(brief, seed=seed), (
            f"SYNTHETIC (generic generator, seed={seed} -- believable fares for ANY "
            "cities/dates in the brief; proves the scorer is reusable, not hard-wired)"
        )

    if letsfg:
        try:
            import fares_letsfg

            legs = fares_letsfg.fetch(brief)
            if legs and all(legs.get(lc.index) for lc in brief.legs):
                return legs, fares_letsfg.source_label()
        except Exception as exc:  # noqa: BLE001 - fallback must never crash
            print(f"[fares] LetsFG source unavailable ({type(exc).__name__}: {exc}); "
                  f"falling back to sample fares.")

    if live:
        try:
            import fares_fli

            legs = fares_fli.fetch(brief)
            if legs and all(legs.get(lc.index) for lc in brief.legs):
                return legs, ("LIVE (fast-flights / Google Flights, no API key; "
                              "EXPERIMENTAL -- prices unreliable, fare brand unverified)")
        except Exception as exc:  # noqa: BLE001 - fallback must never crash
            print(f"[fares] live source unavailable ({type(exc).__name__}: {exc}); "
                  f"falling back to sample fares.")

    import fares_sample

    return fares_sample.fetch(brief), (
        "SAMPLE (curated realistic July 2026 fares -- the default, reliable basis; "
        "run with --live for the experimental live fetch)"
    )
