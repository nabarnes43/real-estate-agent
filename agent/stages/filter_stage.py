"""Stage 3: apply your rules. Every listing is kept and logged with why.

Reads data/details.jsonl, writes data/filter.jsonl. Each record gets
extra["filter"] = {"passed": bool, "reasons": [...why dropped], "flags": [...red flags], "signals": [...]}.
Every rule, its origin and its source: `uv run rules` (agent/rules.py).
Later stages skip records where passed is false. Red flags never drop a listing;
they are warnings shown in the final ranking.

Usage:
    uv run filter
    uv run filter --max-dom 60      # looser freshness rule
"""
import argparse
from datetime import date, datetime

from agent import rules, tracks
from agent.pipeline import Listing, read_stage, write_stage

IN_STAGE = "details"
STAGE = "filter"


def red_flags(l: Listing, kind: str, units: int) -> list[str]:
    flags: list[str] = []
    pr = l.extra.get("public_record") or {}
    use = (pr.get("county_use") or "").upper()

    # Listing and county disagree on what the property is (e.g. "10-bedroom duplex" the county calls single-family).
    # Fulton writes the unit count ("RES 1 FAMILY-101"); DeKalb only says "RESIDENTIAL-R3" for every
    # house, so there is nothing to compare for DeKalb.
    county_says_units = "FAMILY" in use
    county_one_family = "1 FAMILY" in use
    if kind == "multifamily" and units >= 2 and county_one_family:
        flags.append(f"MLS says {units}-unit but county use is '{pr.get('county_use')}'")
    if kind == "single_family" and county_says_units and not county_one_family:
        flags.append(f"MLS says single-family but county use is '{pr.get('county_use')}'")

    # Recent sale: foreclosure, or bought recently and listed well above that price.
    hist = pr.get("sale_history") or []
    last = next((h for h in hist if h.get("price")), None)
    if last:
        sold = datetime.strptime(last["date"], "%Y-%m-%d").date()
        age = (date.today() - sold).days
        if age <= rules.FLIP_WINDOW_DAYS and l.price:
            note = ""
            if age <= rules.FHA_NO_LOAN_DAYS:
                note = " - FHA will not lend on this (owned 90 days or less)"
            elif age <= rules.FHA_REVIEW_DAYS and l.price >= last["price"] * 2:
                note = " - FHA needs a second appraisal (owned 91-180 days, price up 100%+)"
            flags.append(f"flip: bought {last['date']} for ${last['price']:,.0f} ({age} days ago); listed {l.price / last['price'] - 1:+.0%}{note}")
    for s in pr.get("sale_history") or []:       # newest first
        if any(w in (s.get("deed") or "").upper() for w in rules.FORECLOSURE_WORDS):
            paid = f" for ${s['price']:,.0f}" if s.get("price") else ""
            years = (date.today() - datetime.strptime(s["date"], "%Y-%m-%d").date()).days / 365.25
            flags.append(f"foreclosure deed {s['date']}{paid} ({years:.0f} yr ago)")
            break
    if not pr:
        flags.append("no county record loaded")
    return flags


def signals(l: Listing) -> list[str]:
    """Possible upside (not warnings). See rules.RULES."""
    out: list[str] = []
    if l.previous_price and l.price and l.price < l.previous_price:
        out.append(f"price cut from ${l.previous_price:,.0f}")
    return out


def evaluate(l: Listing, max_dom: int) -> dict:
    kind, units, reasons = rules.drop_reasons(l, max_dom)
    return {
        "passed": not reasons,
        "kind": kind,
        "units": units,
        "reasons": reasons,
        "flags": red_flags(l, kind, units),
        "signals": signals(l),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-dom", type=int, default=rules.MAX_DAYS_ON_MARKET,
                    help=f"max days on market (default {rules.MAX_DAYS_ON_MARKET})")
    tracks.add_arg(ap)
    args = ap.parse_args()
    tracks.select(args.track)

    listings = read_stage(IN_STAGE)
    for l in listings:
        l.extra["filter"] = evaluate(l, args.max_dom)
    write_stage(STAGE, listings)

    passed = [l for l in listings if l.extra["filter"]["passed"]]
    print(f"{len(passed)} of {len(listings)} pass\n")
    for l in listings:
        f = l.extra["filter"]
        mark = "PASS" if f["passed"] else "drop"
        why = "; ".join(f["reasons"]) or "-"
        print(f"{mark}  {l.street[:28]:<28} ${l.price or 0:>9,.0f}  {why}")
        for flag in f["flags"]:
            print(f"        ! {flag}")
        for sig in f.get("signals", []):
            print(f"        + {sig}")
    print(f"\n-> data/{tracks.prefix()}{STAGE}.jsonl")


if __name__ == "__main__":
    main()
