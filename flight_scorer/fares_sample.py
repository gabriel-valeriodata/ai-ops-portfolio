"""Hand-built, realistic July-2026 fares for SFO -> BOS -> NYC -> SFO.

Used as the offline fallback when the live source is unreachable. Prices/times
are representative of real summer transcon fares. Each leg deliberately
includes a spread of options (nonstop vs connection, cheap-but-early, red-eye,
basic economy) so the hard filter and the scorer have meaningful choices to
make. Times are LOCAL to each airport.
"""
from __future__ import annotations

from datetime import datetime

from fares import LegOption, Segment, real_duration_minutes


def _dt(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute)


def _seg(carrier, name, no, dep_apt, dep, arr_apt, arr, cabin, basic=False) -> Segment:
    # Compute REAL elapsed air time across time zones (e.g. SFO->BOS at
    # 7:30->16:05 is 5h35m, not the 8h35m a naive subtraction would give).
    dur = real_duration_minutes(dep_apt, dep, arr_apt, arr)
    return Segment(
        carrier=carrier, carrier_name=name, flight_no=no,
        dep_airport=dep_apt, dep_time=dep, arr_airport=arr_apt, arr_time=arr,
        cabin=cabin, basic_economy=basic, duration_minutes=dur,
    )


def fetch(brief) -> dict[int, list[LegOption]]:
    legs: dict[int, list[LegOption]] = {1: [], 2: [], 3: []}

    # === LEG 1: SFO -> BOS, Mon Jul 13 (must land BOS <= 17:00) ===
    legs[1] = [
        # United nonstop, lands 16:05 — within budget, loyalty carrier.
        LegOption(1, 478.0, (
            _seg("UA", "United", "UA 432", "SFO", _dt(7, 13, 7, 30),
                 "BOS", _dt(7, 13, 16, 5), "Economy (Main)"),)),
        # Delta nonstop, lands 15:40.
        LegOption(1, 505.0, (
            _seg("DL", "Delta", "DL 1284", "SFO", _dt(7, 13, 7, 0),
                 "BOS", _dt(7, 13, 15, 40), "Main Cabin"),)),
        # American nonstop, cheapest nonstop but departs 06:50 (pre-7am).
        LegOption(1, 442.0, (
            _seg("AA", "American", "AA 178", "SFO", _dt(7, 13, 6, 50),
                 "BOS", _dt(7, 13, 15, 25), "Main Cabin"),)),
        # JetBlue nonstop, lands 17:10 — VIOLATES land-by-17:00 (filtered).
        LegOption(1, 418.0, (
            _seg("B6", "JetBlue", "B6 680", "SFO", _dt(7, 13, 8, 35),
                 "BOS", _dt(7, 13, 17, 10), "Blue"),)),
        # United 1-stop via ORD, cheapest overall, 50-min layover.
        LegOption(1, 388.0, (
            _seg("UA", "United", "UA 521", "SFO", _dt(7, 13, 6, 0),
                 "ORD", _dt(7, 13, 12, 15), "Economy (Main)"),
            _seg("UA", "United", "UA 1808", "ORD", _dt(7, 13, 13, 5),
                 "BOS", _dt(7, 13, 16, 10), "Economy (Main)"))),
        # Basic economy nonstop — VIOLATES no-basic-economy (filtered).
        LegOption(1, 360.0, (
            _seg("B6", "JetBlue", "B6 612", "SFO", _dt(7, 13, 6, 30),
                 "BOS", _dt(7, 13, 15, 0), "Blue Basic", basic=True),)),
    ]

    # === LEG 2: BOS -> NYC, Wed Jul 15 (depart >= 15:00, same-day arrive) ===
    legs[2] = [
        # Delta Shuttle to LGA.
        LegOption(2, 149.0, (
            _seg("DL", "Delta", "DL 5812", "BOS", _dt(7, 15, 16, 0),
                 "LGA", _dt(7, 15, 17, 35), "Main Cabin"),)),
        # JetBlue to JFK.
        LegOption(2, 129.0, (
            _seg("B6", "JetBlue", "B6 1208", "BOS", _dt(7, 15, 17, 30),
                 "JFK", _dt(7, 15, 19, 5), "Blue"),)),
        # United to EWR — loyalty carrier, departs 15:30.
        LegOption(2, 168.0, (
            _seg("UA", "United", "UA 2145", "BOS", _dt(7, 15, 15, 30),
                 "EWR", _dt(7, 15, 17, 10), "Economy (Main)"),)),
        # American to LGA, evening.
        LegOption(2, 139.0, (
            _seg("AA", "American", "AA 4390", "BOS", _dt(7, 15, 18, 0),
                 "LGA", _dt(7, 15, 19, 40), "Main Cabin"),)),
        # Departs 14:10 — VIOLATES depart>=15:00 (filtered).
        LegOption(2, 119.0, (
            _seg("DL", "Delta", "DL 5780", "BOS", _dt(7, 15, 14, 10),
                 "LGA", _dt(7, 15, 15, 45), "Main Cabin"),)),
        # Basic economy — VIOLATES no-basic-economy (filtered).
        LegOption(2, 99.0, (
            _seg("B6", "JetBlue", "B6 1190", "BOS", _dt(7, 15, 16, 30),
                 "JFK", _dt(7, 15, 18, 5), "Blue Basic", basic=True),)),
    ]

    # === LEG 3: NYC -> SFO, Fri Jul 17 (land SFO < 24:00, prefer no red-eye) ===
    legs[3] = [
        # United nonstop morning from JFK — loyalty carrier, not red-eye.
        LegOption(3, 512.0, (
            _seg("UA", "United", "UA 523", "JFK", _dt(7, 17, 8, 0),
                 "SFO", _dt(7, 17, 11, 35), "Economy (Main)"),)),
        # JetBlue nonstop mid-morning, cheapest nonstop.
        LegOption(3, 467.0, (
            _seg("B6", "JetBlue", "B6 915", "JFK", _dt(7, 17, 9, 30),
                 "SFO", _dt(7, 17, 13, 5), "Blue"),)),
        # United nonstop from EWR, afternoon — loyalty carrier.
        LegOption(3, 498.0, (
            _seg("UA", "United", "UA 1234", "EWR", _dt(7, 17, 17, 0),
                 "SFO", _dt(7, 17, 20, 30), "Economy (Main)"),)),
        # American nonstop evening, lands 21:45 (not a red-eye).
        LegOption(3, 489.0, (
            _seg("AA", "American", "AA 17", "JFK", _dt(7, 17, 18, 0),
                 "SFO", _dt(7, 17, 21, 45), "Main Cabin"),)),
        # United 1-stop via DEN, cheapest — 60-min layover, loyalty.
        LegOption(3, 360.0, (
            _seg("UA", "United", "UA 600", "JFK", _dt(7, 17, 9, 0),
                 "DEN", _dt(7, 17, 11, 30), "Economy (Main)"),
            _seg("UA", "United", "UA 720", "DEN", _dt(7, 17, 12, 30),
                 "SFO", _dt(7, 17, 14, 0), "Economy (Main)"))),
        # Red-eye nonstop, lands 01:35 Jul 18 — VIOLATES land-by-Jul17
        # AND is a red-eye (filtered hard; would also be penalized).
        LegOption(3, 405.0, (
            _seg("DL", "Delta", "DL 422", "JFK", _dt(7, 17, 22, 0),
                 "SFO", _dt(7, 18, 1, 35), "Main Cabin"),)),
    ]

    return legs
