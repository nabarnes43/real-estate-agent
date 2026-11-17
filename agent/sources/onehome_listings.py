"""Stage 1: read listings from a OneHome saved search.

Light touch: opens ONE page (your default saved search, exactly as you'd see
it) and records the listing data that page loads by itself. No extra
requests, no paging. Keeps only the first --limit listings.

Output: data/listings.jsonl (standard Listing records, see agent/pipeline.py)

Usage:
    uv run listings              # first 5 from the default saved search
    uv run listings --limit 3
"""
import argparse
from datetime import date

from playwright.sync_api import sync_playwright

from agent.config import ONEHOME_STATE, ONEHOME_URL
from agent.pipeline import Listing, write_stage

STAGE = "listings"


def _listings_payload(body: dict) -> list[dict] | None:
    """Return the listings array if this GraphQL response is a search result."""
    try:
        return body["data"]["listings"]["listings"]
    except (KeyError, TypeError):
        return None


def fetch_raw(limit: int) -> list[dict]:
    found: list[dict] = []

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
        page.on("response", on_response)
        page.goto(ONEHOME_URL)
        page.wait_for_timeout(1000)
        for _ in range(30):  # wait up to ~30s for the search results
            if found:
                break
            page.wait_for_timeout(1000)
        browser.close()

    if not found:
        raise SystemExit(
            "No listings found. Run `uv run check`; the session may have expired "
            "or OneHome changed its page."
        )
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=5, help="how many listings to keep (default 5)")
    args = ap.parse_args()

    listings = [to_listing(r) for r in fetch_raw(args.limit)]
    write_stage(STAGE, listings)

    print(f"{'MLS':<14} {'Price':>10} {'DOM':>4}  {'Type':<14} Address")
    for l in listings:
        price = f"${l.price:,.0f}" if l.price else "?"
        print(f"{l.id:<14} {price:>10} {l.days_on_market or '':>4}  "
              f"{(l.property_subtype or '')[:14]:<14} {l.street}, {l.zip}")
    print(f"\n{len(listings)} listings -> data/{STAGE}.jsonl")


if __name__ == "__main__":
    main()
