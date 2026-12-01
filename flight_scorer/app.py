"""Streamlit UI for the flight itinerary scorer.

Same pipeline as the CLI -- load a brief, hard-filter, dollar-score -- but in the
browser, with an editable form prefilled with the demo trip, and a data
source selector (Curated sample / Synthetic any-cities / Live experimental /
LetsFG API sandbox).

DESIGN: all of the pipeline logic lives in PURE, importable functions
(`default_params`, `build_brief_from_params`, `run_pipeline`) that do NOT touch
Streamlit, so the whole decision path is testable headless:

    import app
    res = app.run_pipeline(app.default_params())
    res["recommended"]["effective_cost"]   # -> same pick as the CLI

The `st.*` calls are a thin rendering layer at the bottom and only run when the
module is executed under `streamlit run`.
"""
from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta
from typing import Any

from brief import Brief, LegConstraint, SoftWeights, BRIEF
from fares import Itinerary, get_fares
from scoring import Scored, hard_filter, score
from booking_urls import all_booking_urls

SOURCE_CURATED = "Curated sample"
SOURCE_SYNTHETIC = "Synthetic (any cities)"
SOURCE_LIVE = "Live (experimental)"
SOURCE_LETSFG = "LetsFG API (sandbox)"


# --- Pure pipeline (no Streamlit) -------------------------------------------
def default_params() -> dict[str, Any]:
    """Form defaults == the demo trip, derived straight from `brief.BRIEF` so the
    UI's prefilled run reproduces the CLI exactly."""
    legs: list[dict[str, Any]] = []
    for lc in BRIEF.legs:
        legs.append({
            "label": lc.label,
            "origin_airports": list(lc.origin_airports),
            "dest_airports": list(lc.dest_airports),
            "convenience_preferred": list(lc.convenience_preferred),
            "date": (lc.depart_not_before or lc.arrive_not_after).date(),
            "depart_after_enabled": lc.depart_not_before is not None,
            "depart_after_time": (lc.depart_not_before.time()
                                  if lc.depart_not_before else time(15, 0)),
            "arrive_by_enabled": lc.arrive_not_after is not None,
            "arrive_by_time": (lc.arrive_not_after.time()
                               if lc.arrive_not_after else time(23, 59)),
            "arrive_same_day": lc.arrive_same_day,
        })
    w = BRIEF.weights
    return {
        "source": SOURCE_CURATED,
        "seed": 0,
        "title": BRIEF.title,
        "passengers": BRIEF.passengers,
        "no_basic_economy": BRIEF.no_basic_economy,
        "min_layover_minutes": BRIEF.min_layover_minutes,
        "max_layover_minutes": BRIEF.max_layover_minutes,
        "weights": {
            "budget": w.budget,
            "red_eye_penalty": w.red_eye_penalty,
            "connection_penalty": w.connection_penalty,
            "time_value_per_hour": w.time_value_per_hour,
            "time_value_cap": w.time_value_cap,
            "early_departure_hour": w.early_departure_hour,
            "early_departure_penalty": w.early_departure_penalty,
            "loyalty_credit_per_segment": w.loyalty_credit_per_segment,
            "alt_airport_penalty": w.alt_airport_penalty,
        },
        "legs": legs,
    }


def build_brief_from_params(params: dict[str, Any]) -> Brief:
    """Turn the (form-shaped) params dict into a frozen `Brief`."""
    legs: list[LegConstraint] = []
    for i, lp in enumerate(params["legs"], start=1):
        d: date = lp["date"]
        dnb = (datetime.combine(d, lp["depart_after_time"])
               if lp.get("depart_after_enabled") else None)
        ana = (datetime.combine(d, lp["arrive_by_time"])
               if lp.get("arrive_by_enabled") else None)
        legs.append(LegConstraint(
            index=i,
            label=lp["label"],
            origin_airports=tuple(a.strip().upper() for a in lp["origin_airports"] if a.strip()),
            dest_airports=tuple(a.strip().upper() for a in lp["dest_airports"] if a.strip()),
            convenience_preferred=tuple(a.strip().upper() for a in lp.get("convenience_preferred", []) if a.strip()),
            depart_not_before=dnb,
            arrive_not_after=ana,
            arrive_same_day=bool(lp.get("arrive_same_day", False)),
        ))
    wp = params["weights"]
    weights = SoftWeights(
        budget=float(wp["budget"]),
        red_eye_penalty=float(wp["red_eye_penalty"]),
        connection_penalty=float(wp["connection_penalty"]),
        time_value_per_hour=float(wp["time_value_per_hour"]),
        time_value_cap=float(wp["time_value_cap"]),
        early_departure_hour=int(wp["early_departure_hour"]),
        early_departure_penalty=float(wp["early_departure_penalty"]),
        loyalty_credit_per_segment=float(wp["loyalty_credit_per_segment"]),
        alt_airport_penalty=float(wp["alt_airport_penalty"]),
    )
    return Brief(
        title=params.get("title", "Custom brief"),
        passengers=int(params.get("passengers", 1)),
        no_basic_economy=bool(params.get("no_basic_economy", True)),
        min_layover_minutes=int(params["min_layover_minutes"]),
        max_layover_minutes=int(params["max_layover_minutes"]),
        legs=tuple(legs),
        weights=weights,
    )


def _hm(td: timedelta) -> str:
    total = int(td.total_seconds() // 60)
    return f"{total // 60}h{total % 60:02d}m"


def _itinerary_view(it: Itinerary) -> dict[str, Any]:
    """Serializable-ish view of one itinerary for rendering."""
    legs: list[dict[str, Any]] = []
    for o in it.options:
        segs = [{
            "flight_no": s.flight_no,
            "carrier": s.carrier_name,
            "dep_airport": s.dep_airport,
            "dep_time": f"{s.dep_time:%a %b %d %H:%M}",
            "arr_airport": s.arr_airport,
            "arr_time": f"{s.arr_time:%a %b %d %H:%M}",
            "cabin": s.cabin,
        } for s in o.segments]
        legs.append({
            "leg_index": o.leg_index,
            "origin": o.origin,
            "dest": o.dest,
            "kind": "nonstop" if o.is_nonstop else f"{o.stops}-stop",
            "price": o.price,
            "duration": _hm(o.duration),
            "fare_class": o.fare_class,
            "segments": segs,
            "layovers": [{"airport": a, "duration": _hm(l)} for a, l in o.layovers],
        })
    return {
        "legs": legs,
        "total_price": it.total_price,
        "total_travel_time": _hm(it.total_travel_time),
        "contains_red_eye": it.contains_red_eye,
        "connections": it.connections,
        "carriers": sorted(it.carrier_set),
        "fare_unverified": it.fare_unverified,
    }


_TERM_PHRASE = {
    "base_price": "ticket price",
    "avoidance_premium": "red-eye / slower-trip premium",
    "connection_penalty": "connection penalty",
    "early_departure_penalty": "early-departure penalty",
    "alt_airport_penalty": "non-preferred-airport penalty",
    "loyalty_credit": "United/Star loyalty credit",
}


def _one_line_reason(best: Scored, runner: Scored) -> str:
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


def _tradeoffs(brief: Brief, best: Scored) -> list[str]:
    out: list[str] = []
    it = best.itinerary
    w = brief.weights
    if it.total_price > w.budget:
        out.append(f"Total ${it.total_price:.0f} exceeds the ${w.budget:.0f} target budget; "
                   "accepted because the brief allows paying more to avoid a red-eye / save time.")
    if it.contains_red_eye:
        out.append("Recommendation includes a red-eye (chosen only because non-red-eye options "
                   "were worse on net or unavailable).")
    if it.connections:
        out.append(f"{it.connections} connection(s) included (justified by >${w.connection_penalty:.0f} "
                   "savings or no nonstop available).")
    opts = it.options
    for i in range(len(opts) - 1):
        if opts[i].dest != opts[i + 1].origin:
            out.append(f"Leg {opts[i].leg_index} arrives {opts[i].dest} but leg "
                       f"{opts[i + 1].leg_index} departs {opts[i + 1].origin} -- a ground transfer "
                       "is required between those dates.")
    if it.fare_unverified:
        out.append("Fare brand UNVERIFIED on one or more segments: the source could not confirm "
                   "the brand, so the no-basic-economy guarantee is best-effort.")
    return out


def weight_table(brief: Brief) -> list[dict[str, str]]:
    w = brief.weights
    return [
        {"term": "HARD: land-by / depart-after / same-day", "value": "per-leg hard constraints (drop on violation)"},
        {"term": "HARD: layover window", "value": f"{brief.min_layover_minutes}-{brief.max_layover_minutes} min"},
        {"term": "HARD: no basic economy", "value": "enabled" if brief.no_basic_economy else "off"},
        {"term": "base", "value": "= total ticket price"},
        {"term": "avoidance premium", "value": f"+ up to ${w.time_value_cap:.0f} for a red-eye OR 3+ hrs slower (ONE cap)"},
        {"term": "connection penalty", "value": f"+${w.connection_penalty:.0f}/leg (waived if no nonstop)"},
        {"term": "early-departure penalty", "value": f"+${w.early_departure_penalty:.0f}/leg before {w.early_departure_hour}:00"},
        {"term": "non-preferred airport", "value": f"+${w.alt_airport_penalty:.0f}/leg"},
        {"term": "loyalty credit (UA/Star)", "value": f"-${w.loyalty_credit_per_segment:.0f}/segment"},
        {"term": "budget", "value": f"${w.budget:.0f} target; pay up to +${w.time_value_cap:.0f} over it"},
    ]


def run_pipeline(params: dict[str, Any]) -> dict[str, Any]:
    """PURE entry point: params dict -> results dict. No Streamlit, fully testable.

    Returns keys: source_label, brief_title, raw_count, kept_count, rejections,
    recommended, runner_up (incl. one-line reason), tradeoffs, weight_table,
    feasible (bool), and the underlying Scored objects under `_best`/`_runner`.
    """
    brief = build_brief_from_params(params)
    src = params.get("source", SOURCE_CURATED)
    seed = int(params.get("seed", 0))

    if src == SOURCE_SYNTHETIC:
        legs, source_label = get_fares(brief, synthetic=True, seed=seed)
    elif src == SOURCE_LIVE:
        legs, source_label = get_fares(brief, live=True)
    elif src == SOURCE_LETSFG:
        legs, source_label = get_fares(brief, letsfg=True)
    else:
        legs, source_label = get_fares(brief)

    raw_count = sum(len(v) for v in legs.values())
    survivors, rejections = hard_filter(brief, legs)
    kept_count = sum(len(v) for v in survivors.values())
    ranked = score(brief, survivors)

    result: dict[str, Any] = {
        "source_label": source_label,
        "brief_title": brief.title,
        "raw_count": raw_count,
        "kept_count": kept_count,
        "rejections": rejections,
        "weight_table": weight_table(brief),
        "feasible": bool(ranked),
        "recommended": None,
        "runner_up": None,
        "tradeoffs": [],
        "_best": None,
        "_runner": None,
    }
    if not ranked:
        return result

    best = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else None
    result["_best"] = best
    result["recommended"] = {
        "itinerary": _itinerary_view(best.itinerary),
        "breakdown": dict(best.breakdown),
        "effective_cost": best.effective_cost,
        "notes": best.notes,
        "booking_urls": all_booking_urls(best.itinerary, passengers=brief.passengers),
    }
    result["tradeoffs"] = _tradeoffs(brief, best)
    if runner is not None:
        result["_runner"] = runner
        result["runner_up"] = {
            "itinerary": _itinerary_view(runner.itinerary),
            "breakdown": dict(runner.breakdown),
            "effective_cost": runner.effective_cost,
            "delta": round(runner.effective_cost - best.effective_cost, 2),
            "reason": _one_line_reason(best, runner),
        }
    return result


# --- Thin Streamlit rendering (only runs under `streamlit run`) -------------
# Friendlier column headers for the per-segment tables (was raw snake_case).
_SEG_COLS = {
    "flight_no": "Flight", "carrier": "Carrier",
    "dep_airport": "From", "dep_time": "Depart",
    "arr_airport": "To", "arr_time": "Arrive", "cabin": "Cabin",
}


def _summary_band(st, view: dict[str, Any], effective: float | None = None,
                  delta: float | None = None) -> None:
    """Decision-first metric band: the eye lands here (top-left) before the detail.

    Reads left -> right (Z-pattern): the headline 'effective cost' is the actual
    decision number (given a wider column + a bordered 'verdict card' so it anchors
    the eye), then the supporting price / time / connections. `delta`, when passed
    for the runner-up, shows how much more it costs than the pick."""
    with st.container(border=True):
        cols = st.columns([1.4, 1, 1, 0.8])
        cols[0].metric(
            "Effective cost", f"${effective:,.0f}" if effective is not None else "—",
            delta=(f"+${delta:,.0f} vs pick" if delta else None),
            delta_color="inverse",
            help="The dollar-denominated score the recommendation is chosen on "
                 "(price + premiums/penalties - loyalty). Lower wins.")
        cols[1].metric("Total price", f"${view['total_price']:,.0f}")
        cols[2].metric("Total travel time", view["total_travel_time"])
        cols[3].metric("Connections", view["connections"],
                       help="Total layovers across all legs in this itinerary.")
    if view["fare_unverified"]:
        st.warning("Fare brand UNVERIFIED on one or more segments — the "
                   "no-basic-economy guarantee is best-effort.")
    st.caption(
        f"Red-eye: {'YES' if view['contains_red_eye'] else 'no'} "
        f"·  Carriers: {', '.join(view['carriers'])} "
        f"·  Fare brand: {'UNVERIFIED' if view['fare_unverified'] else 'confirmed'}"
    )


def _render_itinerary(st, view: dict[str, Any]) -> None:
    """Per-leg detail tables. The headline metrics live in `_summary_band`, so
    this is purely the supporting detail that sits below the summary."""
    for leg in view["legs"]:
        # Two tiers: a bold route line, then a muted detail caption -- instead of
        # one dense f-string that mixed bold / code-span / plain / italic registers.
        st.markdown(f"**Leg {leg['leg_index']}: {leg['origin']} → {leg['dest']}**")
        st.caption(f"{leg['kind']}  ·  ${leg['price']:,.0f}  ·  {leg['duration']}  ·  {leg['fare_class']}")
        seg_rows = [{_SEG_COLS[k]: v for k, v in seg.items()} for seg in leg["segments"]]
        # st.dataframe (a data grid) renders cell text literally -- unlike st.table,
        # which parses markdown and turned '+ 1,074' / '- 25' into bullet lists.
        st.dataframe(seg_rows, hide_index=True, use_container_width=True)
        for lay in leg["layovers"]:
            st.caption(f"layover @ {lay['airport']}: {lay['duration']}")


def _render_breakdown(st, breakdown: dict[str, float], effective: float) -> None:
    rows = [{"Term": _TERM_PHRASE.get(k, k),
             "Amount ($)": f"{'−' if v < 0 else '+'} {abs(v):,.2f}"}
            for k, v in breakdown.items()]
    rows.append({"Term": "= Effective cost", "Amount ($)": f"{effective:,.2f}"})
    st.dataframe(rows, hide_index=True, use_container_width=True,
                 column_config={
                     "Term": st.column_config.TextColumn("Term", width="large"),
                     "Amount ($)": st.column_config.TextColumn("Amount", width="small"),
                 })


def render() -> None:  # pragma: no cover - exercised only under `streamlit run`
    """Render the full flight scorer UI into the current page. Does NOT call
    set_page_config, so it is safe to embed as a page inside the multipage hub."""
    import streamlit as st

    st.title("Flight Itinerary Tool")
    st.caption("Best end-to-end itinerary via a transparent, dollar-denominated scorer "
               "-- not 'cheapest flight'. Form is prefilled with a demo trip; everything is editable.")

    base = default_params()
    if "params" not in st.session_state:
        st.session_state["params"] = copy.deepcopy(base)

    with st.sidebar:
        st.header("Data source")
        source = st.radio("Fares", [SOURCE_CURATED, SOURCE_SYNTHETIC, SOURCE_LIVE, SOURCE_LETSFG], index=0)
        seed = st.number_input("Synthetic seed", min_value=0, max_value=9999, value=0, step=1)
        st.divider()
        st.header("Global constraints")
        passengers = st.number_input("Passengers", min_value=1, max_value=9, value=base["passengers"])
        no_basic = st.toggle("No basic economy", value=base["no_basic_economy"])
        min_lay = st.number_input("Min layover (min)", min_value=0, max_value=600,
                                  value=base["min_layover_minutes"])
        max_lay = st.number_input("Max layover (min)", min_value=0, max_value=900,
                                  value=base["max_layover_minutes"])
        st.divider()
        st.header("Dollar weights")
        with st.popover("What do these mean?"):
            st.markdown(
                "**Effective cost** = ticket price  \n"
                "+ avoidance premium (red-eye / slow trip — one shared cap)  \n"
                "+ connection penalty per leg  \n"
                "+ early-departure penalty per leg  \n"
                "+ non-preferred-airport penalty per leg  \n"
                "− loyalty credit per segment  \n\n"
                "**Lower effective cost wins.**"
            )
        wp = base["weights"]
        weights = {
            "budget": st.number_input("Budget ($)", value=float(wp["budget"])),
            "red_eye_penalty": st.number_input("Red-eye penalty ($)", value=float(wp["red_eye_penalty"])),
            "connection_penalty": st.number_input("Connection penalty ($)", value=float(wp["connection_penalty"])),
            "time_value_per_hour": st.number_input("Time value / hour ($)", value=float(wp["time_value_per_hour"])),
            "time_value_cap": st.number_input("Time/red-eye premium cap ($)", value=float(wp["time_value_cap"])),
            "early_departure_hour": st.number_input("Early-departure hour", min_value=0, max_value=12,
                                                    value=int(wp["early_departure_hour"])),
            "early_departure_penalty": st.number_input("Early-departure penalty ($)",
                                                       value=float(wp["early_departure_penalty"])),
            "loyalty_credit_per_segment": st.number_input("Loyalty credit / segment ($)",
                                                          value=float(wp["loyalty_credit_per_segment"])),
            "alt_airport_penalty": st.number_input("Non-preferred airport penalty ($)",
                                                   value=float(wp["alt_airport_penalty"])),
        }

    st.subheader("Legs")
    leg_params: list[dict[str, Any]] = []
    for i, lp in enumerate(base["legs"]):
        # Only the first leg is open on load; legs 2-3 collapse so the form isn't
        # ~3 viewports tall before the CTA (their header still shows the route).
        with st.expander(f"Leg {i + 1}: {lp['label']}", expanded=(i == 0)):
            # Row 1 -- identity: four EQUAL columns with short, single-line labels
            # so all four inputs share one baseline (the long "(comma)" labels used
            # to wrap and drop the last field). The comma hint moves to a tooltip.
            c = st.columns(4)
            label = c[0].text_input("Label", value=lp["label"], key=f"label{i}")
            origins = c[1].text_input("Origin airports",
                                      value=", ".join(lp["origin_airports"]), key=f"orig{i}",
                                      help="Comma-separated airport codes, e.g. SFO, OAK, SJC")
            dests = c[2].text_input("Dest airports",
                                    value=", ".join(lp["dest_airports"]), key=f"dest{i}",
                                    help="Comma-separated airport codes")
            pref = c[3].text_input("Preferred origins",
                                   value=", ".join(lp["convenience_preferred"]), key=f"pref{i}",
                                   help="Comma-separated; nudges toward these origins")
            # Row 2 -- timing as an aligned 3x2 grid: all three booleans are toggles
            # on one row (same signifier for the same meaning), each sitting directly
            # above the value it governs on the row below. Same widget type per row
            # => the toggles share a baseline and the fields share a baseline.
            t = st.columns(3)
            sd = t[0].toggle("Arrive same day", value=lp["arrive_same_day"], key=f"sd{i}")
            da_en = t[1].toggle("Depart after", value=lp["depart_after_enabled"], key=f"daen{i}")
            ab_en = t[2].toggle("Arrive by", value=lp["arrive_by_enabled"], key=f"aben{i}")
            v = st.columns(3)
            d = v[0].date_input("Date", value=lp["date"], key=f"date{i}")
            da_t = v[1].time_input("Depart-after time", value=lp["depart_after_time"],
                                   key=f"dat{i}", disabled=not da_en)
            ab_t = v[2].time_input("Arrive-by time", value=lp["arrive_by_time"],
                                   key=f"abt{i}", disabled=not ab_en)
            leg_params.append({
                "label": label,
                "origin_airports": [a for a in origins.split(",")],
                "dest_airports": [a for a in dests.split(",")],
                "convenience_preferred": [a for a in pref.split(",")] if pref.strip() else [],
                "date": d,
                "depart_after_enabled": da_en,
                "depart_after_time": da_t,
                "arrive_by_enabled": ab_en,
                "arrive_by_time": ab_t,
                "arrive_same_day": sd,
            })

    st.divider()
    with st.container(border=True):
        # Centered action zone: one line of guidance above a centered CTA. (The
        # separate blue info box below used to repeat this same instruction.)
        st.markdown(
            "<div style='text-align:center;color:#5B6B66;font-size:0.9rem;"
            "margin:0.25rem 0 0.75rem;'>Pick a data source in the sidebar and "
            "adjust the legs above, then run.</div>",
            unsafe_allow_html=True)
        cta = st.columns([2, 1, 2])
        run = cta[1].button("Run scorer", type="primary", use_container_width=True)
    if not run:
        return

    params = {
        "source": source, "seed": int(seed),
        "title": base["title"], "passengers": int(passengers),
        "no_basic_economy": no_basic,
        "min_layover_minutes": int(min_lay), "max_layover_minutes": int(max_lay),
        "weights": weights, "legs": leg_params,
    }
    with st.spinner("Scoring itineraries…"):
        res = run_pipeline(params)

    # Routine metadata -> a single caption (was a loud off-brand-green success box).
    st.caption(f"Source: {res['source_label']} · {res['kept_count']} of "
               f"{res['raw_count']} leg-options passed the hard filter.")

    if not res["feasible"]:
        st.error("No end-to-end itinerary satisfies all hard constraints.")
        if res["rejections"]:
            st.write("Dropped by the hard filter:")
            st.dataframe([{"Dropped option (reason)": r} for r in res["rejections"]],
                         hide_index=True, use_container_width=True)
        return

    # The four outputs become tabs so comparing the pick vs the runner-up is one
    # click (not 4 scrolls), and tradeoffs / weights stay as one-click reference.
    tab_rec, tab_run, tab_trade, tab_weights = st.tabs(
        ["✅ Recommended", "Runner-up", "Tradeoffs", "Scoring weights"])

    # OUTPUT 1 -- decision-first: verdict band on top, detail below (Z-pattern).
    with tab_rec:
        _summary_band(st, res["recommended"]["itinerary"], res["recommended"]["effective_cost"])
        st.divider()
        _render_itinerary(st, res["recommended"]["itinerary"])
        st.divider()
        st.subheader("Why this one — effective-cost breakdown (all $)")
        _render_breakdown(st, res["recommended"]["breakdown"], res["recommended"]["effective_cost"])
        if res["recommended"]["notes"]:
            st.caption("Notes: " + "; ".join(res["recommended"]["notes"]))

        # Booking links — the user scores the flight, then clicks to book it.
        urls = res["recommended"].get("booking_urls")
        if urls:
            st.divider()
            st.subheader("Book this trip")
            direct = urls.get("direct_offers", [])
            if direct:
                st.caption("Per-leg **direct** links from the LetsFG API point at the exact "
                           "scored flight. The Google/airline links below open a "
                           "search-prefilled page as a fallback.")
                for off in direct:
                    st.link_button(f"Book leg {off['leg_index']} direct ({off['route']})",
                                   off["url"], type="primary", use_container_width=True)
            else:
                st.caption("Links open a search-prefilled page — click the scored flight to book. "
                           "End-to-end API booking is not available (see research/SYNTHESIS.md).")
            if urls["google_flights"]:
                st.link_button("Google Flights (all legs pre-filled)",
                               urls["google_flights"],
                               type=("secondary" if direct else "primary"),
                               use_container_width=True)
            for airline in urls.get("airline_direct", []):
                st.link_button(f"Book on {airline['airline_name']} (first leg only)",
                               airline["url"], use_container_width=False)

    # OUTPUT 2 -- runner-up, with a delta badge showing how much more it costs.
    with tab_run:
        if res["runner_up"]:
            _summary_band(st, res["runner_up"]["itinerary"], res["runner_up"]["effective_cost"],
                          delta=res["runner_up"]["delta"])
            st.divider()
            _render_itinerary(st, res["runner_up"]["itinerary"])
            st.divider()
            st.subheader("Effective-cost breakdown")
            _render_breakdown(st, res["runner_up"]["breakdown"], res["runner_up"]["effective_cost"])
            st.caption(f"Why the recommendation beat it: the pick has a "
                       f"${res['runner_up']['delta']:.2f} lower effective cost — {res['runner_up']['reason']}")
        else:
            st.write("(No second itinerary available.)")

    # OUTPUT 3 -- constraints / tradeoffs.
    with tab_trade:
        if res["tradeoffs"]:
            for t in res["tradeoffs"]:
                st.warning(t)
        else:
            st.write("None. The recommendation satisfies every hard constraint with no material "
                     "soft-preference compromise.")
        if res["rejections"]:
            with st.expander(f"Hard filter dropped {len(res['rejections'])} option(s)"):
                st.dataframe([{"Dropped option (reason)": r} for r in res["rejections"]],
                             hide_index=True, use_container_width=True)

    # OUTPUT 4 -- scoring logic, hard constraints split from soft dollar weights.
    with tab_weights:
        _cfg = {"Term": st.column_config.TextColumn("Scoring term", width="medium"),
                "Value": st.column_config.TextColumn("How it's applied", width="large")}
        hard = [r for r in res["weight_table"] if r["term"].upper().startswith("HARD")]
        soft = [r for r in res["weight_table"] if not r["term"].upper().startswith("HARD")]
        st.caption("**Hard constraints** — an itinerary is dropped if it violates any of these.")
        st.dataframe([{"Term": r["term"], "Value": r["value"]} for r in hard],
                     hide_index=True, use_container_width=True, column_config=_cfg)
        st.caption("**Soft weights** — dollar adjustments that combine into the effective cost.")
        st.dataframe([{"Term": r["term"], "Value": r["value"]} for r in soft],
                     hide_index=True, use_container_width=True, column_config=_cfg)
        st.caption("Decision rule: lowest effective cost wins, where effective cost = price + "
                   "avoidance premium + connections + early + non-preferred airport − loyalty.")
    st.caption("Decision rule: lowest EFFECTIVE COST wins, where effective_cost = price + "
               "avoidance_premium + connections + early + non_preferred_airport - loyalty. "
               "avoidance_premium = min(cap, red_eye + time(>=3h slower)) -- one shared willingness budget.")


def _under_streamlit() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:
        return False


def main() -> None:  # pragma: no cover - standalone `streamlit run app.py` entry
    import streamlit as st
    st.set_page_config(page_title="Flight Itinerary Tool", layout="wide")
    render()


# Auto-run ONLY when this file is the Streamlit entry script (streamlit run
# app.py). When imported as a module (e.g. by the hub's Flight Tool page, or by
# the headless tests), __name__ != "__main__" so nothing renders on import.
if __name__ == "__main__" and _under_streamlit():
    main()
