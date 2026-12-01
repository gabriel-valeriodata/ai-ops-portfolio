"""Flight tool CLI.

Pipeline: load brief -> fetch fares (curated sample by default; --live tries the
experimental fast-flights source via cloakbrowser) -> hard filter -> transparent
dollar-scored ranking -> print the 4 outputs + booking URLs.

Run:  python flight_tool.py            # curated sample fares (default)
      python flight_tool.py --live     # experimental live Google Flights via cloakbrowser
      python flight_tool.py --letsfg   # LetsFG API (free sandbox by default; see fares_letsfg)
      python flight_tool.py --synthetic  # generic synthetic generator (any cities)
"""
from __future__ import annotations

import sys
from datetime import timedelta

from brief import BRIEF
from fares import Itinerary, get_fares
from scoring import Scored, hard_filter, score
from booking_urls import all_booking_urls


def _hm(td: timedelta) -> str:
    total = int(td.total_seconds() // 60)
    return f"{total // 60}h{total % 60:02d}m"


def _print_itinerary(it: Itinerary, indent: str = "  ") -> None:
    for o in it.options:
        first, last = o.segments[0], o.segments[-1]
        kind = "nonstop" if o.is_nonstop else f"{o.stops}-stop"
        print(f"{indent}Leg {o.leg_index}: {first.dep_airport} -> {last.arr_airport}  "
              f"[{kind}]  ${o.price:.0f}  ({_hm(o.duration)})")
        for s in o.segments:
            print(f"{indent}    {s.flight_no:<10} {s.carrier_name:<9} "
                  f"{s.dep_airport} {s.dep_time:%a %b %d %H:%M} -> "
                  f"{s.arr_airport} {s.arr_time:%H:%M}  | {s.cabin}")
        for airport, lay in o.layovers:
            print(f"{indent}    layover @ {airport}: {_hm(lay)}")
    print(f"{indent}{'-' * 50}")
    print(f"{indent}TOTAL PRICE:        ${it.total_price:.0f}")
    print(f"{indent}TOTAL TRAVEL TIME:  {_hm(it.total_travel_time)}")
    print(f"{indent}Red-eye:            {'YES' if it.contains_red_eye else 'no'}   "
          f"Connections: {it.connections}   Carriers: {', '.join(sorted(it.carrier_set))}")


def _print_breakdown(s: Scored, indent: str = "  ") -> None:
    for k, v in s.breakdown.items():
        sign = "-" if v < 0 else "+"
        print(f"{indent}{sign} {k:<22} ${abs(v):>8.2f}")
    print(f"{indent}{'=' * 36}")
    print(f"{indent}= EFFECTIVE COST         ${s.effective_cost:>8.2f}")


def _filter_and_score(legs):
    """Run the hard filter then the scorer for a leg-options dict."""
    survivors, rejections = hard_filter(BRIEF, legs)
    ranked = score(BRIEF, survivors)
    return survivors, rejections, ranked


def main() -> None:
    print("=" * 70)
    print("FLIGHT ITINERARY TOOL")
    print(BRIEF.title)
    print("=" * 70)

    # 1) Fetch fares. Curated sample by default; --live tries the experimental
    #    fast-flights source (then falls back to sample if it fails).
    use_live = "--live" in sys.argv
    use_synth = "--synthetic" in sys.argv
    use_letsfg = "--letsfg" in sys.argv
    legs, source = get_fares(BRIEF, live=use_live, synthetic=use_synth, letsfg=use_letsfg)
    print(f"\nDATA SOURCE: {source}")
    n = sum(len(v) for v in legs.values())
    print(f"Fetched {n} raw leg-options across {len(legs)} legs.")

    # 2) Hard filter + 3) score.
    survivors, rejections, ranked = _filter_and_score(legs)

    # Feasibility fallback: the live endpoint can be reachable yet return a set
    # with no feasible end-to-end itinerary (e.g. far-out dates with sparse
    # published schedules). In that case, fall back to sample fares so the tool
    # still delivers a sane recommendation.
    if not ranked and ("LIVE" in source or "LETSFG" in source):
        print("\n[fares] external source returned data but no itinerary satisfies all hard "
              "constraints (far-out July 2026 schedules are sparse; the LetsFG sandbox "
              "returns synthetic data). Falling back to sample fares.")
        import fares_sample
        legs = fares_sample.fetch(BRIEF)
        source = ("SAMPLE (hand-built realistic July fares; the external source was reachable "
                  "but yielded no feasible itinerary for these dates)")
        print(f"DATA SOURCE: {source}")
        n = sum(len(v) for v in legs.values())
        print(f"Fetched {n} raw leg-options across {len(legs)} legs.")
        survivors, rejections, ranked = _filter_and_score(legs)

    kept = sum(len(v) for v in survivors.values())
    print(f"\nHARD FILTER: {kept} options survived, {len(rejections)} dropped.")
    for r in rejections:
        print(f"  x {r}")

    if not ranked:
        print("\nNo end-to-end itinerary satisfies all hard constraints.")
        return

    best = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else None

    # ---- OUTPUT 1: recommended itinerary ----
    print("\n" + "=" * 70)
    print("1) RECOMMENDED ITINERARY")
    print("=" * 70)
    _print_itinerary(best.itinerary)
    print("\n  Why this one (effective-cost breakdown, all $):")
    _print_breakdown(best)
    if best.notes:
        print("  Notes: " + "; ".join(best.notes))

    # ---- OUTPUT 1b: booking URLs ----
    print("\n  Booking links (score the flight, click to book it yourself):")
    urls = all_booking_urls(best.itinerary, passengers=BRIEF.passengers)
    for off in urls.get("direct_offers", []):
        print(f"  → Book leg {off['leg_index']} direct ({off['route']}): {off['url']}")
    if urls["google_flights"]:
        print(f"  → Google Flights (all legs pre-filled): {urls['google_flights']}")
    for airline in urls["airline_direct"]:
        print(f"  → Book on {airline['airline_name']} (first leg): {airline['url']}")
    if urls.get("direct_offers"):
        print("  Note: the per-leg 'Book direct' links (LetsFG) point at the exact scored "
              "flight; the Google/airline links open a search-prefilled page.")
    else:
        print("  Note: links open a search-prefilled page — click the scored flight to book.")

    # ---- OUTPUT 2: runner-up + one-sentence reason ----
    print("\n" + "=" * 70)
    print("2) RUNNER-UP")
    print("=" * 70)
    if runner:
        _print_itinerary(runner.itinerary)
        _print_breakdown(runner)
        delta = round(runner.effective_cost - best.effective_cost, 2)
        print(f"\n  Why the recommendation beat it: the pick has a "
              f"${delta:.2f} lower effective cost -- {_one_line_reason(best, runner)}")
    else:
        print("  (No second itinerary available.)")

    # ---- OUTPUT 3: unsatisfiable constraints / tradeoffs ----
    print("\n" + "=" * 70)
    print("3) CONSTRAINTS NOT FULLY SATISFIED + TRADEOFFS")
    print("=" * 70)
    issues = _tradeoffs(best)
    if issues:
        for i in issues:
            print(f"  - {i}")
    else:
        print("  None. The recommendation satisfies every hard constraint with no "
              "material soft-preference compromise (see the breakdown above).")

    # ---- OUTPUT 4: scoring logic / weights ----
    print("\n" + "=" * 70)
    print("4) SCORING LOGIC & WEIGHTS (all in dollars -> 'effective cost')")
    print("=" * 70)
    _print_weights()


_TERM_PHRASE = {
    "base_price": "ticket price",
    "avoidance_premium": "red-eye / slower-trip premium",
    "connection_penalty": "connection penalty",
    "early_departure_penalty": "early-departure penalty",
    "alt_airport_penalty": "non-preferred-airport penalty",
    "loyalty_credit": "United/Star loyalty credit",
}


def _one_line_reason(best: Scored, runner: Scored) -> str:
    """Name only the cost terms that actually differ between the two, so the
    explanation always matches the real breakdown (never invents a red-eye)."""
    keys = set(best.breakdown) | set(runner.breakdown)
    diffs: list[tuple[float, str]] = []
    for k in keys:
        d = runner.breakdown.get(k, 0.0) - best.breakdown.get(k, 0.0)
        if abs(d) >= 0.01:
            phrase = _TERM_PHRASE.get(k, k)
            if k == "base_price":
                if d > 0:
                    diffs.append((abs(d), f"the runner-up costs ${d:.0f} more in {phrase}"))
                else:
                    diffs.append((abs(d), f"the runner-up is ${-d:.0f} cheaper in {phrase}"))
            elif d > 0:
                diffs.append((abs(d), f"it carries ${d:.0f} more {phrase}"))
            else:
                diffs.append((abs(d), f"the pick earns ${-d:.0f} more {phrase}"))
    if not diffs:
        return "the two are effectively tied on every priced term."
    diffs.sort(reverse=True)
    return "; ".join(text for _, text in diffs[:2]) + "."


def _tradeoffs(best: Scored) -> list[str]:
    out: list[str] = []
    it = best.itinerary
    if it.total_price > BRIEF.weights.budget:
        out.append(f"Total ${it.total_price:.0f} exceeds the ${BRIEF.weights.budget:.0f} "
                   "target budget; accepted because the brief allows paying more to avoid a "
                   "red-eye / save time.")
    if it.contains_red_eye:
        out.append("Recommendation includes a red-eye (chosen only because non-red-eye "
                   "options were worse on net or unavailable).")
    if it.connections:
        out.append(f"{it.connections} connection(s) included (justified by >$"
                   f"{BRIEF.weights.connection_penalty:.0f} savings or no nonstop available).")
    # Inter-leg airport mismatch: e.g. land at JFK but next leg departs EWR.
    opts = it.options
    for i in range(len(opts) - 1):
        if opts[i].dest != opts[i + 1].origin:
            out.append(
                f"Leg {opts[i].leg_index} arrives {opts[i].dest} but leg "
                f"{opts[i + 1].leg_index} departs {opts[i + 1].origin} -- a ground "
                f"transfer between these airports is required between those dates.")
    # Live fare brand could not be verified against the no-basic-economy rule.
    if it.fare_unverified:
        out.append("Fare brand UNVERIFIED on one or more live segments: Google Flights' "
                   "economy results don't expose the brand, so the no-basic-economy "
                   "constraint is best-effort (cabin=economy) rather than confirmed.")
    return out


def _print_weights() -> None:
    w = BRIEF.weights
    rows = [
        ("HARD (filter, drop on violation)", ""),
        ("  land-by / depart-after / same-day", "per-leg hard constraints"),
        ("  layover window", f"{BRIEF.min_layover_minutes}-{BRIEF.max_layover_minutes} min"),
        ("  no basic economy", "any leg -> dropped"),
        ("SOFT (priced into effective cost)", ""),
        ("  base", "= total ticket price"),
        ("  avoidance premium", f"+ up to ${w.time_value_cap:.0f} for a red-eye OR being 3+ hrs"),
        ("    (single budget, red-eye+time)", "    slower than fastest; ONE cap, not summed"),
        ("  connection penalty", f"+${w.connection_penalty:.0f}/leg (waived if no nonstop)"),
        ("  early-departure penalty", f"+${w.early_departure_penalty:.0f}/leg before {w.early_departure_hour}:00"),
        ("  non-preferred airport", f"+${w.alt_airport_penalty:.0f}/leg (e.g. OAK/SJC vs SFO)"),
        ("  loyalty credit (UA/Star)", f"-${w.loyalty_credit_per_segment:.0f}/segment"),
        ("  budget", f"${w.budget:.0f} target; founder pays up to +${w.time_value_cap:.0f} over it"),
    ]
    for label, val in rows:
        print(f"  {label:<38} {val}")
    print("\n  Decision rule: lowest EFFECTIVE COST wins, where")
    print("    effective_cost = price + avoidance_premium + connections + early")
    print("                     + non_preferred_airport - loyalty")
    print("  avoidance_premium = min($400, red_eye($400 if any) + time(>=3h slower)),")
    print("  so a red-eye and a slow trip share ONE ~$400 willingness budget.")
    print("  Every term is dollars, so each trade-off is explainable in dollars.")


if __name__ == "__main__":
    main()
