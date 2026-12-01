"""LetsFG API fare adapter -- normalizes the LetsFG flight-search API into the
common LegOption/Segment schema so the rest of the tool is unchanged.

WHY THIS EXISTS
    LetsFG (https://github.com/LetsFG/LetsFG) fronts 400+ airlines behind one
    search API and, crucially, returns a per-offer ``booking_url`` straight to
    the airline/OTA. That makes it a cleaner live source than the
    fast-flights / Google scraper (``fares_fli.py``): no stealth browser, no
    bot-blocking, and a real booking link instead of a reverse-engineered one.

ONE HONEST LIMITATION (validated against the OpenAPI spec, ``models/flights.py``
and a real sandbox payload): LetsFG exposes NO fare-brand / basic-economy field
-- only ``cabin_class`` (economy / premium / business / first) and a free-text
``conditions`` dict. So, exactly like the Google source, we CANNOT confirm a
fare is non-basic. Every segment is therefore marked ``basic_economy=None``
("unverified"); the existing ``fare_unverified`` plumbing surfaces the caveat in
the CLI/UI. The tool does NOT rely on LetsFG for the no-basic-economy HARD
filter -- that stays enforceable only on the curated sample fares.

ENDPOINT / AUTH  (sandbox now, live later == a base-URL + header swap)
    Default: the FREE, no-auth SANDBOX, which returns the real response *schema*
    with synthetic data -- ideal for wiring/testing at zero cost. Two env vars
    switch it to real data with no code change:

        LETSFG_SEARCH_URL  override the endpoint. Set it to the production
                           ``https://letsfg.co/developers/api/v1/flights/search``
                           to go live.
        LETSFG_API_KEY     if set, sent as the ``X-API-Key`` header (required by
                           the paid Developer API; ignored by the sandbox).

    NOTE: the sandbox returns implausible fares/times, so a sandbox run rarely
    yields a brief-feasible itinerary -- that is expected. ``get_fares()`` then
    transparently falls back to sample fares. Point LETSFG_SEARCH_URL at the
    production endpoint (with a key) for data you can actually book.

Zero new dependencies: HTTP is done with the standard-library ``urllib``.
"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime

from fares import LegOption, Segment

_SANDBOX_URL = "https://letsfg.co/developers/api/v1/sandbox/flights/search"

# The brief is economy-only. LetsFG's cabin enum is M=economy, W=premium,
# C=business, F=first. (Note: 'M' returns basic AND standard economy -- the API
# can't distinguish them, which is the documented fare-brand limitation.)
_CABIN_CODE = "M"

_MAX_QUERIES_PER_LEG = 6   # stay polite: cap the origin/dest fan-out per leg
_HTTP_TIMEOUT = 30         # seconds per request

# letsfg.co sits behind Cloudflare, which returns HTTP 403 (error 1010,
# "browser_signature_banned") to the default Python-urllib User-Agent. A normal
# browser UA is required for the API to respond at all. Override with the
# LETSFG_USER_AGENT env var if needed.
_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)


def _search_url() -> str:
    return os.environ.get("LETSFG_SEARCH_URL", _SANDBOX_URL).strip() or _SANDBOX_URL


def _is_sandbox() -> bool:
    return "sandbox" in _search_url().lower()


def source_label() -> str:
    """Human-readable data-source label (mirrors the other adapters). Includes
    the LETSFG marker used by the CLI/UI feasibility fallback."""
    where = ("SANDBOX (free, no auth -- synthetic data, real schema)"
             if _is_sandbox() else "LIVE Developer API")
    return (f"LETSFG {where}: real per-offer booking_url; fare brand NOT exposed "
            "by the API, so no-basic-economy is best-effort (cabin=economy), not confirmed")


def _post(payload: dict) -> dict:
    """POST a JSON search body and return the decoded response. Raises on any
    HTTP/decoding error (callers decide whether to skip or propagate)."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(_search_url(), data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", os.environ.get("LETSFG_USER_AGENT", _DEFAULT_USER_AGENT))
    api_key = os.environ.get("LETSFG_API_KEY")
    if api_key:
        req.add_header("X-API-Key", api_key.strip())
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _to_dt(value) -> datetime | None:
    """Parse a LetsFG naive-local ISO timestamp ('2026-07-13T20:00:00').
    Returns None on anything unparseable so the caller can drop the offer rather
    than invent a constraint-critical time."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _cabin_label(raw) -> str:
    """LetsFG 'economy' -> display 'Economy'. The label is cosmetic; the fare
    brand is not exposed regardless."""
    if not raw or not isinstance(raw, str):
        return "Economy"
    return raw.strip().title()


def _segments_from(offer_leg: dict | None) -> list[Segment] | None:
    """Normalize a LetsFG outbound/inbound object into our Segment list. Returns
    None if any segment has an untrustworthy time or missing airport, so the
    whole offer is dropped (never partially built)."""
    segs_raw = (offer_leg or {}).get("segments") or []
    if not segs_raw:
        return None
    segments: list[Segment] = []
    for s in segs_raw:
        dep = _to_dt(s.get("departure"))
        arr = _to_dt(s.get("arrival"))
        origin = (s.get("origin") or "").upper()
        dest = (s.get("destination") or "").upper()
        if dep is None or arr is None or not origin or not dest:
            return None
        dur = s.get("duration_seconds")
        dur_min = int(dur // 60) if isinstance(dur, (int, float)) and dur > 0 else None
        code = (s.get("airline") or "??").upper()
        segments.append(Segment(
            carrier=code,
            carrier_name=s.get("airline_name") or code,
            flight_no=s.get("flight_no") or f"{code} (LetsFG)",
            dep_airport=origin,
            dep_time=dep,
            arr_airport=dest,
            arr_time=arr,
            cabin=_cabin_label(s.get("cabin_class")),
            # LetsFG exposes no fare brand -> cannot confirm non-basic economy.
            basic_economy=None,
            duration_minutes=dur_min,
        ))
    return segments


def fetch(brief) -> dict[int, list[LegOption]]:
    """Query LetsFG for every allowed (origin, dest) pair per leg and merge the
    results, normalizing each offer into a LegOption (carrying its booking_url).
    Raises if any leg yields no usable options, so ``get_fares()`` can fall back.
    Returns {leg_index: [LegOption, ...]}."""
    legs: dict[int, list[LegOption]] = {}

    for lc in brief.legs:
        ref = lc.depart_not_before or lc.arrive_not_after
        if ref is None:
            raise RuntimeError(f"leg {lc.index} has no date to query LetsFG with")
        date_str = ref.strftime("%Y-%m-%d")

        # Explore the brief's accepted alternates (e.g. OAK/SJC for leg 1,
        # JFK/LGA/EWR for legs 2 & 3), not just the first airport.
        pairs = [(o, d) for o in lc.origin_airports for d in lc.dest_airports]
        pairs = pairs[:_MAX_QUERIES_PER_LEG]

        options: list[LegOption] = []
        seen: set[tuple] = set()
        for origin, dest in pairs:
            payload = {
                "origin": origin,
                "destination": dest,
                "date_from": date_str,
                "adults": brief.passengers,
                "cabin": _CABIN_CODE,
            }
            try:
                body = _post(payload)
            except Exception:
                continue  # one pair failing must not sink the whole leg

            for offer in body.get("offers", []) or []:
                price = offer.get("price")
                if not isinstance(price, (int, float)) or price <= 0:
                    continue
                segments = _segments_from(offer.get("outbound"))
                if not segments:
                    continue  # only one-way legs are used; ignore any inbound
                book = offer.get("booking_url") or None
                # De-dupe identical rows returned across overlapping queries.
                key = (round(float(price), 2),
                       tuple((s.dep_airport, s.dep_time, s.arr_airport, s.arr_time)
                             for s in segments))
                if key in seen:
                    continue
                seen.add(key)
                options.append(LegOption(lc.index, float(price), tuple(segments),
                                         booking_url=book))

        if not options:
            raise RuntimeError(f"LetsFG returned no usable options for leg {lc.index}")
        legs[lc.index] = options

    return legs
