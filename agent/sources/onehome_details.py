"""Stage 2: open each listing page and record the full MLS listing + county record.

Reads data/listings.jsonl. For each listing it opens the OneHome listing page
(your logged-in session, one page at a time, 3-8 s pause between pages) and
records what the page loads by itself: the MLS listing (ListingById) and the
county public record (PrdById). Nothing extra is requested.

Listings that already fail your rules (price, status, days on market) are skipped without
opening a page. Listings already in data/details.jsonl are reused, so re-runs don't reload pages.

Output: data/details.jsonl (same Listing records, plus extra["detail"] and
extra["public_record"]; the full payloads are kept in raw).

Usage:
    uv run details              # first 5 listings
    uv run details --limit 25   # all of them (a few minutes at human pace)
"""
import argparse
import random

from playwright.sync_api import sync_playwright

from agent import rules
from agent.config import ONEHOME_STATE
from agent.models.onehome_listing import ListingDetail
from agent.models.onehome_public_record import PublicRecord
from agent import tracks
from agent.pipeline import Listing, read_stage, stage_path, write_stage

IN_STAGE = "listings"
STAGE = "details"
LISTING_PAGE = "https://portal.onehome.com/en-US/property/{id}"
WANTED = ("ListingById", "PrdById")


def capture_page(page, row_id: str) -> dict:
    """Open one listing page; return {"ListingById": body, "PrdById": body}."""
    got: dict = {}

    def on_response(resp):
        if "graphql" not in resp.url:
            return
        try:
            op = (resp.request.post_data_json or {}).get("operationName")
            if op in WANTED and op not in got:
                got[op] = resp.json()
        except Exception:
            pass

    page.on("response", on_response)
    try:
        page.goto(LISTING_PAGE.format(id=row_id))
        for _ in range(15):  # up to ~15 s for both responses
            if all(op in got for op in WANTED):
                break
            page.wait_for_timeout(1000)
    finally:
        page.remove_listener("response", on_response)
    return got


def _num(x):
    try:
        return float(str(x).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None


def _sale_history(pr_raw: dict) -> list[dict]:
    """County sale history, newest first: [{"date": "2024-12-30", "price": 385000.0 or None, "deed": "WARRANTY DEED"}].

    The county lists one deed type per sale, in the same order. If the counts ever differ, deed is None
    rather than guessed."""
    pdata = pr_raw.get("propertyData") or {}
    dates = [d for d in str(pdata.get("sevaxShistSaleDate") or "").split(",")]
    prices = str(pdata.get("actSevaxShistSalePrice") or "").split(",")
    deeds = [x.strip() for x in str(pdata.get("sevaxShistDocumentType") or "").split(", ") if x.strip()]
    dates_ok = [d for d in dates if len(d.strip()) == 8 and d.strip().isdigit()]
    aligned = len(deeds) == len(dates_ok) == len(dates)
    out = []
    for i, d in enumerate(dates):
        d = d.strip()
        if len(d) == 8 and d.isdigit():
            price = _num(prices[i]) if i < len(prices) and prices[i].strip() else None
            out.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "price": price, "deed": deeds[i] if aligned else None})
    return out


def summarize(listing: Listing, got: dict) -> None:
    """Fill listing.extra / listing.raw from the captured payloads."""
    detail_raw = ((got.get("ListingById") or {}).get("data") or {}).get("listingDetail") or {}
    detail = ListingDetail.model_validate(detail_raw)
    p = detail.property
    extra_p = (p.model_extra or {}) if p else {}
    # One entry per unit: bedrooms, baths and the listing agent's stated rent (0 or blank when not given).
    unit_mix = [{"beds": _num(u.get("UnitTypeBedsTotal")), "baths": _num(u.get("UnitTypeBathsTotal")),
                 "listed_rent": _num(u.get("UnitTypeActualRent")) or None}
                for u in (detail_raw.get("unitType") or [])]
    units = extra_p.get("NumberOfUnitsTotal") or len(unit_mix) or None

    summaries = ((((got.get("PrdById") or {}).get("data") or {}).get("prdById") or {})
                 .get("searchResultData") or {}).get("propertySummaryList") or []
    pr_raw = summaries[0] if summaries else {}
    pr = PublicRecord.model_validate(pr_raw)
    pd_, pc = pr.property_data, pr.property_code_data

    listing.url = LISTING_PAGE.format(id=listing.raw.get("id"))
    listing.extra["detail"] = {
        "units": _num(units),
        "unit_mix": unit_mix,
        "gross_income": _num(extra_p.get("GrossIncome")),
        "annual_tax": p.tax_annual_amount if p else None,
        "tax_year": p.tax_year if p else None,
        "year_built": p.year_built if p else None,
        "living_area": (p.living_area_total or _num(p.living_area)) if p else None,
        "lot_acres": p.lot_size_acres if p else None,
        "beds": p.bedrooms_total if p else None,
        "baths": p.bathrooms_total_integer if p else None,
        "hoa_fee": _num(p.association_fee) if p else None,
        "hoa_frequency": p.association_fee_frequency if p else None,
        "mls_zoning": p.zoning if p else None,
        "remarks": p.public_remarks if p else None,
    }
    listing.extra["public_record"] = {
        "county": getattr(pd_, "county", None),
        "county_use": (pd_.county_use_desc if pd_ else None) or (pc.county_use_desc if pc else None),
        "zoning": (pd_.zoning if pd_ else None) or (pc.zoning if pc else None),
        "year_built": pd_.year_built if pd_ else None,
        "building_sq_ft": pd_.building_sq_ft if pd_ else None,
        "stories": pd_.stories if pd_ else None,
        "owner_occupied": (pd_.owner_occupied if pd_ else None),
        "last_sale_date": pd_.sale_date if pd_ else None,
        "last_sale_price": _num((pr_raw.get("propertyData") or {}).get("salePrice")),
        "sale_history": _sale_history(pr_raw),
        "deed_type": (pd_.deed_type if pd_ else None) or (pc.deed_type if pc else None),
        "assessed_total": (pd_.assessed_total_val_amt if pd_ else None),
        "market_total": (pd_.market_total_val_amt if pd_ else None),
        "property_tax": (pd_.property_tax_amount if pd_ else None),
        "tax_year": _num((pr_raw.get("propertyData") or {}).get("taxYear")),
        "flood_zone": (pd_.spatial_flood_zone_desc if pd_ else None),
    }
    # Full payloads (minus photos) so later stages never need to reload the page.
    listing.raw["detail"] = {k: v for k, v in detail_raw.items() if k not in ("media", "sourceMedia")}
    listing.raw["public_record"] = pr_raw


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=5, help="how many listings to open (default 5)")
    ap.add_argument("--max-dom", type=int, default=rules.MAX_DAYS_ON_MARKET,
                    help=f"skip listings up longer than this (default {rules.MAX_DAYS_ON_MARKET})")
    tracks.add_arg(ap)
    args = ap.parse_args()
    tracks.select(args.track)

    # Don't open pages for listings that already fail your rules on search data alone.
    everything = read_stage(IN_STAGE)
    listings = [l for l in everything if not rules.drop_reasons(l, args.max_dom)[2]]
    print(f"{len(everything)} in search, {len(everything) - len(listings)} skipped on price/status/days on market")
    listings = listings[: args.limit]
    done = {l.id: l for l in read_stage(STAGE)} if stage_path(STAGE).exists() else {}
    todo = [l for l in listings if l.id not in done]
    print(f"{len(listings)} listings, {len(listings) - len(todo)} already have details, opening {len(todo)}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(storage_state=str(ONEHOME_STATE)).new_page()
        for i, l in enumerate(todo, 1):
            if i > 1:
                page.wait_for_timeout(random.uniform(3000, 8000))  # human pace
            print(f"  [{i}/{len(todo)}] {l.street}")
            got = capture_page(page, l.raw["id"])
            missing = [op for op in WANTED if op not in got]
            if "ListingById" in missing:
                print(f"      skipped: page didn't load the listing data ({', '.join(missing)} missing)")
                continue
            summarize(l, got)
            done[l.id] = l
            if missing:
                print(f"      note: {', '.join(missing)} missing (no county record)")
        browser.close()

    # Reused records keep their page data, but price, days on market, area tag and the rest come from today's search.
    out = []
    for l in listings:
        old = done.get(l.id)
        if old is None:
            continue
        if old is not l:
            l.extra = {**old.extra, **l.extra}
            l.raw = {**old.raw, **l.raw}
        l.url = l.url or old.url or LISTING_PAGE.format(id=l.raw.get("id"))
        out.append(l)
    write_stage(STAGE, out)
    print(f"\n{len(out)} listings -> data/{tracks.prefix()}{STAGE}.jsonl")


if __name__ == "__main__":
    main()
