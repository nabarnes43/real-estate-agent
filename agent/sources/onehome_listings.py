"""Stage 1: read listings from a OneHome saved search.

Light touch: opens the OneHome portal once and records the listing data that
page loads by itself (100 per request; asking for more takes one extra request per
100, with a pause). The portal always fires one search when it opens, and we replace
that whole search with ours (agent/tracks.py `search_query`: for sale or coming soon,
GA, property type, price cap from agent/rules.py, beds/baths for houses, and the area
outline from agent/areas.txt). Nothing from your saved search is inherited, so
changing the saved search in OneHome does not change our results. Each listing is
tagged with its neighborhood and whether that neighborhood is on your list
(`extra["area"]["selected"]`).
Use --area saved to keep the saved search's own drawn area instead.

Output: data/listings.jsonl (standard Listing records, see agent/pipeline.py)

Usage:
    uv run listings              # first 25, in your neighborhood list
    uv run listings --limit 100
    uv run listings --area saved # your saved search's own drawn area
"""
import argparse
from datetime import date

from playwright.sync_api import sync_playwright

from agent import tracks
from agent.areas import WEST_BOX, CityLimits, WestArea, load_area
from agent.config import ONEHOME_STATE, ONEHOME_URL
from agent.pipeline import Listing, write_stage
from agent.sources.onehome_query import more_pages, search_router

STAGE = "listings"


def _listings_payload(body: dict) -> list[dict] | None:
    """Return the listings array if this GraphQL response is a search result."""
    try:
        return body["data"]["listings"]["listings"]
    except (KeyError, TypeError):
        return None


# A box around metro Atlanta: the multi track is limited by city name, not by an outline.
METRO_BOX = [{"latitude": a, "longitude": b} for a, b in
             ((33.5, -84.7), (33.5, -84.1), (34.1, -84.1), (34.1, -84.7))]


def _inside(area, row: dict) -> bool:
    p = row.get("property") or {}
    return area.tag(p.get("Latitude"), p.get("Longitude")) is not None


def _wanted(track, area, row: dict) -> bool:
    """Does this search row belong to the track (right type, right place)?"""
    p = row.get("property") or {}
    if track.subtypes and p.get("PropertySubType") not in track.subtypes:
        return False
    if track.region == "west":
        return _west().tag(p.get("Latitude"), p.get("Longitude")) is not None
    if track.cities is not None:
        # The MLS "City" field is a mailing label (30349, 30360 and others say Atlanta but are outside it),
        # so the real test is the official city limits.
        return _limits().place(p.get("Latitude"), p.get("Longitude")) is not None
    return area is None or _inside(area, row)


_LIMITS = []
_WEST = []


def _west() -> WestArea:
    if not _WEST:
        _WEST.append(WestArea())
    return _WEST[0]


def _limits() -> CityLimits:
    if not _LIMITS:
        _LIMITS.append(CityLimits())
    return _LIMITS[0]


def fetch_raw(limit: int, area_name: str = "zones") -> list[dict]:
    track = tracks.current()
    found: list[dict] = []
    west = track.region == "west"
    area = load_area() if area_name == "zones" and track.cities is None and not west else None
    polygon = (METRO_BOX if track.cities is not None else
               [{"latitude": a, "longitude": b} for a, b in WEST_BOX] if west else
               (area.onehome_polygon() if area else None))
    page_size = min(100, max(limit, 25))
    handler, state = search_router(polygon=polygon, size=page_size, query=tracks.search_query(track))

    def on_response(resp):
        if found or "graphql" not in resp.url:
            return
        try:
            rows = _listings_payload(resp.json())
        except Exception:
            return
        if rows:
            found.extend(rows)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(ONEHOME_STATE))
        page = context.new_page()
        page.route("**/graphql*", handler)
        page.on("response", on_response)
        page.goto(ONEHOME_URL)
        page.wait_for_timeout(1000)
        for _ in range(30):  # wait up to ~30s for the search results
            if found:
                break
            page.wait_for_timeout(1000)
        # More than one page wanted: same search, next pages, one request each with a pause.
        # With a neighborhood list, check the rows against the real neighborhood shapes
        # and keep paging (one request per page, with a pause) until enough are inside.
        def enough(rows):
            return sum(_wanted(track, area, r) for r in rows) >= limit

        if found and len(found) >= page_size and not enough(found):
            found.extend(more_pages(context, state, 10_000, page_size, wait=page.wait_for_timeout,
                                    enough=lambda extra: enough(found + extra)))
        browser.close()

    if not found:
        raise SystemExit(
            "No listings found. Run `uv run check`; the session may have expired "
            "or OneHome changed its page."
        )
    found = [r for r in found if _wanted(track, area, r)]
    return found[:limit]


def to_listing(row: dict) -> Listing:
    p = row.get("property") or {}
    street = " ".join(
        str(x) for x in (
            p.get("StreetNumber"), p.get("StreetDirPrefix"), p.get("StreetName"),
            p.get("StreetSuffix"), p.get("StreetDirSuffix"),
        ) if x
    )
    if p.get("UnitNumber"):
        street += f" #{p['UnitNumber']}"

    list_date = p.get("ListingContractDate")
    dom = (date.today() - date.fromisoformat(list_date)).days if list_date else None
    mls = p.get("OriginatingSystemName") or "MLS"

    return Listing(
        id=f"{mls}:{p.get('ListingId')}",
        source="onehome",
        mls_number=str(p.get("ListingId")),
        url=None,  # filled in by the detail stage once the page URL is verified
        street=street or None,
        city=p.get("City"),
        state=p.get("StateOrProvince"),
        zip=p.get("PostalCode"),
        lat=p.get("Latitude"),
        lon=p.get("Longitude"),
        status=p.get("StandardStatus") or p.get("MlsStatus"),
        property_type=p.get("PropertyType"),
        property_subtype=p.get("PropertySubType"),
        price=p.get("ListPrice"),
        previous_price=p.get("PreviousListPrice"),
        list_date=list_date,
        days_on_market=dom,
        last_change=p.get("MajorChangeType"),
        last_change_at=p.get("MajorChangeTimestamp"),
        beds=p.get("BedroomsTotal"),
        baths=p.get("BathroomsTotalInteger") or None,
        sqft=p.get("LivingArea") or p.get("BuildingAreaTotal") or None,
        lot_acres=p.get("LotSizeArea") if p.get("LotSizeUnits") == "Acres" else None,
        raw={k: v for k, v in row.items() if k != "media"},
    )


def _hood(l) -> str:
    a = l.extra.get("area") or {}
    return (a.get("neighborhood") or "(no neighborhood)") + ("" if a.get("selected") else " *")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=25, help="how many listings to keep (default 25)")
    ap.add_argument("--area", choices=("zones", "saved"), default="zones",
                    help="zones = your neighborhood list (default); saved = the saved search's own area")
    tracks.add_arg(ap)
    args = ap.parse_args()
    track = tracks.select(args.track)

    listings = [to_listing(r) for r in fetch_raw(args.limit, args.area)]
    if track.cities is not None:
        for l in listings:
            pl = _limits().place(l.lat, l.lon)
            l.extra["area"] = {"selected": True, "zone": pl["city"], "neighborhood": pl["neighborhood"]}
    elif track.region == "west":
        for l in listings:
            l.extra["area"] = _west().tag(l.lat, l.lon)
    elif args.area == "zones":
        area = load_area()
        for l in listings:
            l.extra["area"] = area.tag(l.lat, l.lon)
    write_stage(STAGE, listings)

    print(f"{'MLS':<14} {'Price':>10} {'DOM':>4}  {'Type':<14} {'Neighborhood':<20} Address")
    for l in listings:
        price = f"${l.price:,.0f}" if l.price else "?"
        print(f"{l.id:<14} {price:>10} {l.days_on_market or '':>4}  "
              f"{(l.property_subtype or '')[:14]:<14} {_hood(l):<20} {l.street}, {l.zip}")
    if args.area == "zones" and track.cities is None:
        n_out = sum(not l.extra["area"]["selected"] for l in listings)
        print(f"\n* = inside the outline but not on your list ({n_out} of {len(listings)})")
    print(f"\n{len(listings)} listings -> data/{tracks.prefix()}{STAGE}.jsonl")


if __name__ == "__main__":
    main()
