"""Transparent, dollar-denominated scoring engine.

Two stages, both brief-agnostic (they read everything from the `Brief`):

  1. hard_filter()  -- drops any LegOption that violates a hard constraint.
  2. score()        -- builds end-to-end itineraries and expresses each as a
                       single "effective cost" in dollars:

        effective_cost = total_price
                       + red_eye_penalty      (if any leg is a red-eye)
                       + connection_penalty   (per connecting leg, unless that
                                               leg has no nonstop option)
                       + early_departure      (per leg departing pre-07:00)
                       + time_penalty         (vs. the fastest survivor, capped)
                       - loyalty_credit        (per United/Star segment)

Lowest effective cost wins. Every term is in dollars, so the pick is fully
explainable ("we paid $X more here to avoid a Y").
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from fares import Itinerary, LegOption


# --- Stage 1: hard filter ---------------------------------------------------
def hard_filter(brief, legs: dict[int, list[LegOption]]) -> tuple[dict[int, list[LegOption]], list[str]]:
    """Return (surviving_options_by_leg, rejection_notes)."""
    survivors: dict[int, list[LegOption]] = {}
    notes: list[str] = []

    for lc in brief.legs:
        kept: list[LegOption] = []
        for opt in legs.get(lc.index, []):
            reason = _violation(brief, lc, opt)
            if reason is None:
                kept.append(opt)
            else:
                notes.append(f"Leg {lc.index}: dropped {_label(opt)} -- {reason}")
        survivors[lc.index] = kept
    return survivors, notes


def _label(opt: LegOption) -> str:
    flights = " + ".join(s.flight_no for s in opt.segments)
    return f"{flights} ({opt.origin}->{opt.dest}, ${opt.price:.0f})"


def _violation(brief, lc, opt: LegOption) -> str | None:
    if opt.origin not in lc.origin_airports:
        return f"origin {opt.origin} not allowed"
    if opt.dest not in lc.dest_airports:
        return f"dest {opt.dest} not allowed"
    if brief.no_basic_economy and opt.has_basic_economy:
        return "basic economy not allowed"
    if lc.depart_not_before and opt.dep_time < lc.depart_not_before:
        return f"departs {opt.dep_time:%H:%M} before required {lc.depart_not_before:%H:%M}"
    if lc.arrive_not_after and opt.arr_time > lc.arrive_not_after:
        return f"arrives {opt.arr_time:%b %d %H:%M} after limit {lc.arrive_not_after:%b %d %H:%M}"
    if lc.arrive_same_day and opt.arr_time.date() != opt.dep_time.date():
        return "does not arrive same day"
    for airport, lay in opt.layovers:
        mins = lay.total_seconds() / 60
        if mins < brief.min_layover_minutes:
            return f"layover {airport} {int(mins)}min < {brief.min_layover_minutes}min"
        if mins > brief.max_layover_minutes:
            return f"layover {airport} {int(mins)}min > {brief.max_layover_minutes}min"
    return None


# --- Stage 2: score ---------------------------------------------------------
@dataclass
class Scored:
    itinerary: Itinerary
    effective_cost: float
    breakdown: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def score(brief, survivors: dict[int, list[LegOption]]) -> list[Scored]:
    """Build all end-to-end combos from survivors and rank by effective cost."""
    legs_in_order = [survivors[lc.index] for lc in brief.legs]
    if any(len(opts) == 0 for opts in legs_in_order):
        return []

    itineraries = [Itinerary(tuple(combo)) for combo in itertools.product(*legs_in_order)]

    # Which legs have NO nonstop survivor? (connection there is "only option")
    leg_has_nonstop = {
        lc.index: any(o.is_nonstop for o in survivors[lc.index]) for lc in brief.legs
    }
    lc_by_index = {lc.index: lc for lc in brief.legs}

    fastest_hours = min(it.total_travel_time.total_seconds() / 3600 for it in itineraries)

    w = brief.weights
    scored: list[Scored] = []
    for it in itineraries:
        b: dict[str, float] = {}
        notes: list[str] = []
        b["base_price"] = it.total_price

        # --- Single willingness premium (the traveler pays up to $400 to avoid a
        # red-eye OR to save 3+ hrs). These are ONE budget, not two: a red-eye
        # contributes the full premium; being 3+ hrs slower than the fastest
        # option contributes a time component that only switches on past the 3h
        # THRESHOLD (the traveler pays to save 3+ hrs, not any minute).
        # The COMBINED premium is capped at a single ~$400 ceiling so the model
        # never justifies paying more than the traveler's stated ceiling.
        hours = it.total_travel_time.total_seconds() / 3600
        delta_hours = hours - fastest_hours
        red_component = w.red_eye_penalty if it.contains_red_eye else 0.0
        if delta_hours >= 3.0:
            time_component = min(w.time_value_cap, delta_hours * w.time_value_per_hour)
        else:
            time_component = 0.0
        premium = min(w.time_value_cap, red_component + time_component)
        if premium > 0.01:
            b["avoidance_premium"] = round(premium, 2)
            if red_component:
                notes.append("contains a red-eye leg (founder would pay to avoid)")
            if time_component:
                notes.append(f"{delta_hours:.1f}h slower than the fastest option (>=3h threshold)")

        # Connection penalty, waived on legs where nonstop isn't available.
        conn_pen = 0.0
        for o in it.options:
            if not o.is_nonstop and leg_has_nonstop[o.leg_index]:
                conn_pen += w.connection_penalty
                notes.append(f"leg {o.leg_index} is a connection")
            elif not o.is_nonstop:
                notes.append(f"leg {o.leg_index} connection (only option, no penalty)")
        if conn_pen:
            b["connection_penalty"] = conn_pen

        # Early-departure penalty.
        early = 0.0
        for o in it.options:
            if o.dep_time.hour < w.early_departure_hour:
                early += w.early_departure_penalty
                notes.append(f"leg {o.leg_index} departs {o.dep_time:%H:%M} (pre-{w.early_departure_hour}:00)")
        if early:
            b["early_departure_penalty"] = early

        # Convenience penalty for a non-preferred home airport (OAK/SJC vs SFO).
        alt = 0.0
        for o in it.options:
            pref = lc_by_index[o.leg_index].convenience_preferred
            if pref and o.origin not in pref:
                alt += w.alt_airport_penalty
                notes.append(f"leg {o.leg_index} uses {o.origin} (not preferred {'/'.join(pref)})")
        if alt:
            b["alt_airport_penalty"] = alt

        # Loyalty credit (United/Star), per qualifying segment.
        loyal = sum(
            w.loyalty_credit_per_segment
            for o in it.options for s in o.segments
            if s.carrier in w.loyalty_carriers
        )
        if loyal:
            b["loyalty_credit"] = -loyal

        eff = round(sum(b.values()), 2)
        if it.total_price > w.budget:
            notes.append(f"over ${w.budget:.0f} budget by ${it.total_price - w.budget:.0f}")
        scored.append(Scored(it, eff, b, notes))

    # Primary: lowest effective cost. Tie-break: shorter total travel time, then
    # earlier home arrival -- so equal-dollar ties resolve to the better trip
    # deterministically rather than by enumeration order.
    scored.sort(key=lambda s: (
        s.effective_cost,
        s.itinerary.total_travel_time.total_seconds(),
        s.itinerary.options[-1].arr_time,
    ))
    return scored
