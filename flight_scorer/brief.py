"""Demo trip brief encoded as structured, reusable data.

This module is PURE DATA. It holds the hard constraints (used as a filter) and
the soft-preference weights (used by the dollar-denominated scorer). Swap this
file out and the rest of the tool works unchanged for a different brief.

All soft weights are expressed in US dollars so every scoring decision is
explainable as a single "effective cost".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class LegConstraint:
    """Hard constraints for a single leg. A leg option that violates ANY of
    these is dropped before scoring."""
    index: int
    label: str
    origin_airports: tuple[str, ...]
    dest_airports: tuple[str, ...]
    # Earliest allowed local departure (inclusive). None = no lower bound.
    depart_not_before: Optional[datetime] = None
    # Latest allowed local arrival (inclusive). None = no upper bound.
    arrive_not_after: Optional[datetime] = None
    # Must arrive on the same calendar date it departs.
    arrive_same_day: bool = False
    # Origin airports that are "convenient" (no penalty). Other allowed origins
    # are accepted but incur a small convenience penalty so an alternate only
    # wins when it CLEARLY beats the preferred one. Empty = all equally fine.
    convenience_preferred: tuple[str, ...] = ()


@dataclass(frozen=True)
class SoftWeights:
    """Soft-preference weights, all in dollars. The scorer turns each into a
    penalty (adds to effective cost) or credit (subtracts)."""
    budget: float = 1500.0
    # Founder will pay up to this much extra to avoid a red-eye.
    red_eye_penalty: float = 400.0
    # A connection is only worth it if it beats nonstop by more than this.
    connection_penalty: float = 250.0
    # Value of saving travel time: rate per hour, capped. (3+ hrs ~ $400.)
    time_value_per_hour: float = 133.34
    time_value_cap: float = 400.0
    # Small dislike of departures before this local hour.
    early_departure_hour: int = 7
    early_departure_penalty: float = 40.0
    # Mild United/Star-Alliance loyalty bonus, per segment flown on a partner.
    loyalty_credit_per_segment: float = 25.0
    loyalty_carriers: tuple[str, ...] = ("UA", "AC", "LH", "NH", "SQ", "TK")
    # Small convenience penalty for using a non-preferred home airport (e.g.
    # OAK/SJC instead of SFO): the brief accepts them only if they CLEARLY win.
    alt_airport_penalty: float = 75.0


@dataclass(frozen=True)
class Brief:
    title: str
    passengers: int
    no_basic_economy: bool
    max_layover_minutes: int
    min_layover_minutes: int
    legs: tuple[LegConstraint, ...]
    weights: SoftWeights = field(default_factory=SoftWeights)


# --- Demo trip, decoded -----------------------------------------------------
# Demo dates are in July 2026.
def _dt(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute)


BRIEF = Brief(
    title="Founder multi-city: SFO -> BOS -> NYC -> SFO (July 2026)",
    passengers=1,
    no_basic_economy=True,
    min_layover_minutes=45,
    max_layover_minutes=150,  # 2.5 hrs
    legs=(
        LegConstraint(
            index=1,
            label="SFO -> Boston (BOS)",
            origin_airports=("SFO", "OAK", "SJC"),
            dest_airports=("BOS",),
            # SFO is the founder's home airport; OAK/SJC only if they clearly win.
            convenience_preferred=("SFO",),
            # Mon Jul 13, must land BOS no later than 5:00pm local.
            arrive_not_after=_dt(7, 13, 17, 0),
        ),
        LegConstraint(
            index=2,
            label="Boston (BOS) -> New York (JFK/LGA/EWR)",
            origin_airports=("BOS",),
            dest_airports=("JFK", "LGA", "EWR"),
            # Wed Jul 15, depart after 3:00pm; must be in NYC by end of day.
            depart_not_before=_dt(7, 15, 15, 0),
            arrive_not_after=_dt(7, 15, 23, 59),
            arrive_same_day=True,
        ),
        LegConstraint(
            index=3,
            label="New York -> SFO (home)",
            origin_airports=("JFK", "LGA", "EWR"),
            dest_airports=("SFO",),
            # Fri Jul 17, must land SFO before midnight Jul 17.
            arrive_not_after=_dt(7, 17, 23, 59),
        ),
    ),
)
