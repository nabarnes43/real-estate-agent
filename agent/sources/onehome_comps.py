"""Sold comps: what similar houses in your search area actually sold for.

The search is written out in agent/tracks.py (`sold_query`: sold, Georgia, the track's property type;
nothing is inherited from a saved search) over the zone outline from agent/areas.txt: every sale inside
it is kept and tagged with its neighborhood. One request per 100 sales, with a pause between, as the page itself would.
Houses (`--track single`) and 2-4 unit buildings (`--track multi`) get separate comps.

Output (multi_ prefix for the multifamily track):
    data/comps_sold.jsonl   one row per sold listing
    data/comps.json         $/sqft and sale-to-list ratio, by neighborhood, ZIP and overall

Usage:
    uv run comps                 # houses, last 12 months, up to 3,000 sold listings
    uv run comps --track multi   # 2-4 unit buildings
    uv run comps --months 6 --size 50
"""
import argparse
import json
import statistics
from datetime import date, datetime, timedelta

from playwright.sync_api import sync_playwright

from agent.areas import load_area
from agent import tracks
from agent.config import DATA_DIR, ONEHOME_STATE, ONEHOME_URL
from agent.sources.onehome_query import more_pages, search_router

MIN_ZIP_SAMPLE = 5  # fewer sold comps than this in a neighborhood or ZIP: fall back to the next wider one


def fetch_sold(size: int, area_name: str = "zones", track=None) -> list[dict]:
    track = track or tracks.current()
    found: list[dict] = []
    if track.region == "west":   # the west-side comparison area
        from agent.areas import WEST_BOX
        polygon = [{"latitude": a, "longitude": b} for a, b in WEST_BOX]
    else:
        polygon = load_area().onehome_polygon() if area_name == "zones" else None
    page_size = min(100, size)
    handler, state = search_router(polygon=polygon, size=page_size, query=tracks.sold_query(track))

    def on_response(resp):
        if found or "graphql" not in resp.url:
            return
        try:
            body = resp.json()
            if (resp.request.post_data_json or {}).get("operationName") != "GetListings":
                return
            rows = body["data"]["listings"]["listings"]
        except Exception:
            return
        if rows and state["edited"]:
            found.extend(rows)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(ONEHOME_STATE))
        page = context.new_page()
        page.route("**/graphql*", handler)
        page.on("response", on_response)
        page.goto(ONEHOME_URL)
        for _ in range(40):
            if found:
                break
            page.wait_for_timeout(1000)
        if found and size > len(found) and len(found) >= page_size:
            found.extend(more_pages(context, state, size - len(found), page_size, wait=page.wait_for_timeout))
        browser.close()
    if track.subtypes:   # houses: keep single-family only (the portal's "House" type also holds other subtypes)
        found = [r for r in found if (r.get("property") or {}).get("PropertySubType") in track.subtypes]
    if not found:
        raise SystemExit("No sold listings came back. Run `uv run check`; the session may have expired.")
    return found


UNITS = {"Duplex": 2, "Triplex": 3, "Quadruplex": 4}


def to_row(r: dict, per: str = "sqft") -> dict | None:
    """One sold listing. `per` = what the price is divided by: "sqft" (houses) or "unit" (2-4 unit buildings: their sold rows
    carry no square footage or bedrooms, only the subtype, so Duplex = 2, Triplex = 3, Quadruplex = 4; "Other" is skipped).
    The result is stored as "ppsf" whichever it is; the summary says which."""
    p = r.get("property") or {}
    price = p.get("ClosePrice")
    sqft = p.get("LivingArea") or p.get("LivingAreaTotal") or p.get("BuildingAreaTotal")
    measure = sqft if per == "sqft" else UNITS.get(p.get("PropertySubType"))
    if not price or not measure or p.get("StandardStatus") != "Closed":
        return None
    # For a closed listing, the last change is the closing (sold) date.
    closed = (p.get("MajorChangeTimestamp") or "")[:10]
    list_price = p.get("OriginalListPrice") or p.get("ListPrice")
    return {
        "id": f"{p.get('OriginatingSystemName') or 'MLS'}:{p.get('ListingId')}",
        "zip": p.get("PostalCode"),
        "lat": p.get("Latitude"),
        "lon": p.get("Longitude"),
        "closed": closed,
        "close_price": price,
        "list_price": list_price,
        "sqft": sqft,
        "beds": p.get("BedroomsTotal"),
        "ppsf": price / measure,
        "sale_to_list": price / list_price if list_price else None,
        "p": {k: v for k, v in p.items() if v not in (None, "")},   # everything the feed gave for the sale, kept for later
    }


def stats(rows: list[dict]) -> dict:
    return {
        "n": len(rows),
        "median_ppsf": round(statistics.median(r["ppsf"] for r in rows), 2),
        "median_price": round(statistics.median(r["close_price"] for r in rows)),
        "median_sale_to_list": round(statistics.median(
            r["sale_to_list"] for r in rows if r["sale_to_list"]), 4) if any(r["sale_to_list"] for r in rows) else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--months", type=int, default=12, help="only sales in the last N months (default 12)")
    ap.add_argument("--size", type=int, default=3000, help="max sold listings to request (default 3000)")
    ap.add_argument("--area", choices=("zones", "saved"), default="zones",
                    help="zones = your neighborhood list (default); saved = the saved search's own area")
    tracks.add_arg(ap)
    args = ap.parse_args()
    track = tracks.select(args.track)
    COMPS_JSON = DATA_DIR / f"{track.prefix}comps.json"
    COMPS_ROWS = DATA_DIR / f"{track.prefix}comps_sold.jsonl"

    raw = fetch_sold(args.size, args.area, track)
    cutoff = (date.today() - timedelta(days=30 * args.months)).isoformat()
    per = "sqft" if track.kind == "single_family" else "unit"
    # Keep every sale ever seen: the portal's sold feed only reaches back about ten months, so the history grows from here.
    HISTORY = DATA_DIR / f"{track.prefix}comps_history.jsonl"
    seen = {}
    if HISTORY.exists():
        for ln in HISTORY.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                x = json.loads(ln)
                seen[x["id"]] = x
    new = [x for x in (to_row(r, per) for r in raw) if x]
    added = sum(x["id"] not in seen for x in new)
    for x in new:
        seen[x["id"]] = x
    HISTORY.write_text(chr(10).join(json.dumps(x) for x in seen.values()) + chr(10), encoding="utf-8")
    print(f"comps history: {added} new sales saved, {len(seen)} in total ({HISTORY.name})")
    rows = [dict(x) for x in seen.values() if x["closed"] >= cutoff]
    if args.area == "zones":
        if track.region == "west":
            from agent.areas import WestArea
            area = WestArea()
        else:
            area = load_area()
        tagged = [(x, area.tag(x["lat"], x["lon"])) for x in rows]
        rows = [x for x, t in tagged if t]
        for x, t in tagged:
            if t:
                x["zone"], x["neighborhood"], x["selected"] = t["zone"], t["neighborhood"], t["selected"]
        print(f"{len(rows)} of {len(tagged)} sales are inside the search outline "
              f"({sum(x['selected'] for x in rows)} in your neighborhoods)")
    if not rows:
        raise SystemExit(f"{len(raw)} sold listings came back but none usable in the last {args.months} months.")

    by_zip: dict[str, list[dict]] = {}
    by_hood: dict[str, list[dict]] = {}
    for r in rows:
        by_zip.setdefault(r["zip"], []).append(r)
        if r.get("neighborhood"):
            by_hood.setdefault(r["neighborhood"], []).append(r)
    summary = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "months": args.months,
        "unit": per,
        "first_sale": min(r["closed"] for r in rows),
        "last_sale": max(r["closed"] for r in rows),
        "overall": stats(rows),
        "by_neighborhood": {h: {**stats(v), "selected": bool(v[0].get("selected"))} for h, v in sorted(by_hood.items())},
        "by_zip": {z: stats(v) for z, v in sorted(by_zip.items())},
        "min_zip_sample": MIN_ZIP_SAMPLE,
    }
    DATA_DIR.mkdir(exist_ok=True)
    COMPS_JSON.write_text(json.dumps(summary, indent=1))
    COMPS_ROWS.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    o = summary["overall"]
    print(f"{len(rows)} usable sales, closed {summary['first_sale']} to {summary['last_sale']} (of {len(raw)} returned)")
    if summary["first_sale"] > cutoff:
        if len(raw) >= args.size:
            print(f"note: hit the {args.size}-listing cap before reaching {args.months} months back; raise --size")
        else:
            print(f"note: OneHome's sold feed only goes back to {summary['first_sale']} for this search "
                  f"(fewer than the {args.months} months asked for)")
    print()
    print("(* = inside the outline but not on your list)")
    print(f"{'Neighborhood':<24}{'sales':>6}{'$/sqft':>9}{'median price':>14}{'sale/list':>11}")
    for h, s in summary["by_neighborhood"].items():
        flag = "" if s["n"] >= MIN_ZIP_SAMPLE else "  (too few; ranks use the ZIP)"
        print(f"{h + ('' if s['selected'] else ' *'):<24}{s['n']:>6}{s['median_ppsf']:>9.0f}{s['median_price']:>14,}{(s['median_sale_to_list'] or 0):>11.1%}{flag}")
    print()
    print(f"{'ZIP':<24}{'sales':>6}{'$/sqft':>9}{'median price':>14}{'sale/list':>11}")
    for z, s in summary["by_zip"].items():
        print(f"{z:<24}{s['n']:>6}{s['median_ppsf']:>9.0f}{s['median_price']:>14,}{(s['median_sale_to_list'] or 0):>11.1%}")
    print(f"{'ALL':<24}{o['n']:>6}{o['median_ppsf']:>9.0f}{o['median_price']:>14,}{(o['median_sale_to_list'] or 0):>11.1%}")
    print(f"\n-> {COMPS_JSON.name}, {COMPS_ROWS.name} (in data/)")


if __name__ == "__main__":
    main()
