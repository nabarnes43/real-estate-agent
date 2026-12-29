"""Stage 4: rent, taxes, insurance, underwriting and ranking.

Reads data/filter.jsonl (only listings that passed) and data/comps.json (from `uv run comps`).
For each listing:
  - price vs area: its $/sqft against sold comps in the same neighborhood (or ZIP, or all areas, when too few sales) (below / at / above market)
  - rent: RentCast estimate (cached; counted against your monthly ceiling)
  - taxes (price x 40% x millage) and insurance estimates
  - underwriting with your defaults, then "what makes it work"
Ranks by highest IRR; a tie goes to the earlier break-even year.

Output: data/rank.jsonl, data/rank.md and data/rank.html (every number at a glance, one link per listing).

Usage:
    uv run rank                    # RentCast OFF: no API calls (cached estimates are still used, they're free)
    uv run rank --max-rent-calls 25   # allow up to 25 new RentCast calls
"""
import argparse
import json
from dataclasses import asdict

from agent import tracks
from agent.analysis import access, crime
from agent.analysis import analyze, rank_report
from agent.analysis.costs import annual_insurance, annual_tax
from agent.analysis.underwrite import Assumptions, Deal, underwrite
from agent.config import DATA_DIR
from agent.areas import load_area
from agent.analysis import livein
from agent.pipeline import Listing, read_stage, write_stage
from agent.sources import rentcast

IN_STAGE = "filter"
STAGE = "rank"
PROFILE = livein.load_profile()
AT_MARKET_BAND = 0.05  # within +/-5% of the area $/sqft counts as "at" market


def price_vs_area(l: Listing, comps: dict | None) -> dict | None:
    # The MLS sometimes leaves square footage blank; the county record has it.
    sqft = l.sqft or (l.extra.get("public_record") or {}).get("building_sq_ft")
    try:
        sqft = float(str(sqft).replace(",", "")) if sqft else None
    except ValueError:
        sqft = None
    unit = (comps or {}).get("unit", "sqft")
    if unit == "unit":   # 2-4 unit buildings: the sold feed has no square footage, so compare price per unit
        sqft = l.extra["filter"].get("units") or None
    if not comps or not l.price or not sqft:
        return None
    # Narrowest comp group with enough sales: neighborhood, then ZIP, then everything.
    tag = l.extra.get("area") or (load_area().tag(l.lat, l.lon) if comps.get("by_neighborhood") else None)
    hood = (tag or {}).get("neighborhood")
    n, z = comps.get("by_neighborhood", {}).get(hood), comps["by_zip"].get(l.zip)
    ok = lambda g: g and g["n"] >= comps["min_zip_sample"]
    basis, label = ((n, hood) if ok(n) else (z, f"ZIP {l.zip}") if ok(z) else (comps["overall"], "all areas"))
    ppsf = l.price / sqft
    diff = ppsf / basis["median_ppsf"] - 1
    verdict = "below" if diff < -AT_MARKET_BAND else "above" if diff > AT_MARKET_BAND else "at"
    return {"unit": "unit" if unit == "unit" else "sf", "ppsf": round(ppsf, 1), "area_ppsf": basis["median_ppsf"], "basis": label,
            "n": basis["n"], "diff": round(diff, 3), "verdict": verdict}


def analyze_listing(l: Listing, a: Assumptions, rent_calls_left: list[int]) -> dict:
    """Return the extra["rank"] record for one listing."""
    f = l.extra["filter"]
    out: dict = {"status": "analyzed"}
    if f["kind"] not in ("single_family", "multifamily"):
        return {"status": "skipped", "why": f"{f['kind']} is out of scope"}

    address = f"{l.street}, {l.city}, {l.state} {l.zip}"
    # One rent estimate per unit (a single-family house is one unit). Same beds/baths in the same building = one call.
    if f["kind"] == "single_family":
        units = [(l.beds, l.baths, l.sqft, "Single Family", None)]
    else:
        mix = (l.extra.get("detail") or {}).get("unit_mix") or []
        if not mix:
            return {"status": "not analyzed", "why": "no unit mix in the listing"}
        units = [(m["beds"], m["baths"], None, "Multi-Family", m.get("listed_rent")) for m in mix]
    ests = []
    for beds, baths, sqft, ptype, listed in units:
        cached = rentcast.is_cached(address, ptype, beds, baths, sqft)
        if not cached and rent_calls_left[0] <= 0:
            return {"status": "not analyzed", "why": "RentCast is off (use --max-rent-calls N to allow N new calls)"}
        try:
            e = rentcast.estimate_rent(address, ptype, beds, baths, sqft)
        except rentcast.RentCastError as ex:
            return {"status": "not analyzed", "why": str(ex)[:160]}
        if not cached:
            rent_calls_left[0] -= 1
        ests.append((e, beds, baths, listed))
    est = type("Est", (), {"rent": sum(e.rent for e, *_ in ests), "low": sum(e.low for e, *_ in ests),
                           "high": sum(e.high for e, *_ in ests), "comp_count": min(e.comp_count for e, *_ in ests)})

    pr = l.extra.get("public_record") or {}
    tax, tax_src, tax_exact = annual_tax(l.price, l.city, pr.get("county"))
    ins = annual_insurance(l.price, f["units"])
    deal = Deal(price=l.price, monthly_rent=est.rent, annual_tax=tax, annual_insurance=ins)
    result = underwrite(deal, a)
    y1 = result.years[0]
    mine = livein.your_monthly_cost((y1.mortgage + y1.expenses + y1.pmi) / 12, [e.rent for e, *_ in ests],
                                    a.vacancy_pct, PROFILE.roommate_share)
    if PROFILE.current_housing is not None:
        mine["vs_now"] = round(PROFILE.current_housing - mine["your_cost"])   # positive = cheaper than today
    if PROFILE.apartment_total is not None:
        # the whole house's cost (nobody else paying) against the whole apartment (everybody's share): like for like
        mine["vs_apartment"] = round(PROFILE.apartment_total - mine["house_cost"])   # positive = cheaper than the whole apartment

    out.update({
        "unit_rents": [{"beds": b, "baths": ba, "rent": round(e.rent), "listed_rent": lr} for e, b, ba, lr in ests],
        "live_in": mine,
        "access": access.for_point(l.lat, l.lon),
        "crime": crime.for_point(l.lat, l.lon),
        "rent": est.rent, "rent_low": est.low, "rent_high": est.high, "rent_comps": est.comp_count,
        "tax": round(tax), "tax_source": tax_src, "tax_exact": tax_exact,
        "insurance": round(ins),
        "cash_invested": round(result.cash_invested),
        "year1_cash_flow": round(result.first_year_cash_flow),
        "breakeven_year": result.breakeven_year,
        "breakeven_cash_flow": next((round(y.cash_flow) for y in result.years if y.year == result.breakeven_year), None),
        "irr": result.irr,
        "total_profit": round(result.total_profit),
        "cap_rate": result.cap_rate,
        "meets_target": analyze.meets_target(result),
        "min_rent": analyze.min_rent(deal, a),
        "max_price": analyze.max_price(deal, a),
    })
    return out


def sort_key(l: Listing) -> tuple:
    r = l.extra["rank"]
    if r["status"] != "analyzed":
        return (1, 0, 0)
    return (0, *analyze.rank_values(r["irr"], r["breakeven_year"]))


def _hood(l: Listing) -> str:
    a = l.extra.get("area") or {}
    return ((a.get("neighborhood") or "-") + ("" if a.get("selected", True) else " *"))[:18]


def fmt_table(rows: list[Listing]) -> str:
    head = (f"{'#':>2} {'Address':<27}{'Neighborhood':<19}{'Price':>9} {'vs area':<13}{'Rent':>6} {'IRR':>6} {'Yr1 CF':>8} {'You/mo':>7} {'B/E yr':>6} {'B/E CF':>7}"
            f" {'Works at':<22}")
    lines = [head, "-" * len(head)]
    for i, l in enumerate(rows, 1):
        r, pva = l.extra["rank"], l.extra.get("price_vs_area")
        area = f"{pva['verdict']} {pva['diff']:+.0%}" if pva else "n/a"
        if r["status"] != "analyzed":
            lines.append(f"{'-':>2} {l.street[:26]:<27}{_hood(l):<19}{l.price:>9,.0f} {area:<13}  ({r['status']}: {r['why']})")
            continue
        be = r["breakeven_year"] or "never"
        be_cf = f"{r['breakeven_cash_flow']:,}" if r.get("breakeven_cash_flow") is not None else "-"
        irr = f"{r['irr']:.1%}" if r["irr"] is not None else "n/a"
        works = ""
        if r["meets_target"]:
            works = "meets target now"
        elif r["max_price"] or r["min_rent"]:
            mp = f"<=${r['max_price']/1000:,.0f}k" if r["max_price"] else "no price"
            mr = f"or rent ${r['min_rent']:,.0f}" if r["min_rent"] else ""
            works = f"{mp} {mr}".strip()
        lines.append(f"{i:>2} {l.street[:26]:<27}{_hood(l):<19}{l.price:>9,.0f} {area:<13}{r['rent']:>6,.0f} {irr:>6}"
                     f" {r['year1_cash_flow']:>8,} {r['live_in']['your_cost']:>7,} {be:>6} {be_cf:>7} {works:<22}")
        for flag in l.extra["filter"]["flags"]:
            lines.append(f"{'':>5}! {flag}")
        for sig in l.extra["filter"].get("signals", []):
            lines.append(f"{'':>5}+ {sig}")
    lines.append("\n! = red flag to check   + = possible upside   * = inside the search outline but not on your neighborhood list (kept for comparison)")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-rent-calls", type=int, default=0,
                    help="new RentCast calls to allow in this run (default 0 = off); cached ones are free")
    tracks.add_arg(ap)
    args = ap.parse_args()
    track = tracks.select(args.track)

    comps_file = DATA_DIR / f"{track.prefix}comps.json"
    comps = json.loads(comps_file.read_text()) if comps_file.exists() else None
    if not comps:
        print(f"note: no {comps_file.name} yet; run `uv run comps --track {track.name}` for price-vs-area labels."+chr(10))

    a = Assumptions()
    from agent import excluded
    passed_on = excluded.load()   # skipped or disliked: no rent lookup spent on them
    listings = [l for l in read_stage(IN_STAGE) if l.extra["filter"]["passed"] and l.id not in passed_on]
    calls_left = [args.max_rent_calls]
    used_before = rentcast.calls_this_month()
    for l in listings:
        l.extra["price_vs_area"] = price_vs_area(l, comps)
        l.extra["rank"] = analyze_listing(l, a, calls_left)
    listings.sort(key=sort_key)
    write_stage(STAGE, listings)

    table = fmt_table(listings)
    notes = [
        f"\nAssumptions: {a.down_pct:.0f}% down, {a.rate_pct}% rate, PMI {a.pmi_pct}% until 80% LTV, "
        f"vacancy {a.vacancy_pct}%, {a.appreciation_pct}% appreciation, {a.hold_years}-yr hold, sell cost {a.sell_cost_pct}%.",
        f"Target: break-even by year {analyze.TARGET_BREAKEVEN_YEAR} and IRR above {analyze.TARGET_IRR:.1%} (S&P 500).",
        f"RentCast calls this month: {rentcast.calls_this_month()} (this run: {rentcast.calls_this_month() - used_before}).",
        "Rents are RentCast estimates; taxes and insurance are estimates (see README). Verify before offering.",
    ]
    (DATA_DIR / f"{tracks.prefix()}rank.md").write_text(rank_report.markdown(listings, notes), encoding="utf-8")
    (DATA_DIR / f"{tracks.prefix()}rank.html").write_text(rank_report.html(listings, notes), encoding="utf-8")
    print(table)
    print("\n".join(notes))
    print(f"\n-> data/{tracks.prefix()}{STAGE}.jsonl, data/{tracks.prefix()}rank.md (links), data/{tracks.prefix()}rank.html (open in a browser)")


if __name__ == "__main__":
    main()
