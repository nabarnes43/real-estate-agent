"""Your search rules (from the Notion plan) in one place."""

# Single-family: judged on its own as a rental. Conversion potential is only a label.
SINGLE_FAMILY_MAX_PRICE = 500_000
# Multifamily: 2-4 units. 5+ units is out of scope (commercial loan, 20-25% down).
MULTIFAMILY_MAX_PRICE = 700_000
MULTIFAMILY_UNITS = (2, 4)

# Skip listings that have been up longer than this.
MAX_DAYS_ON_MARKET = 30

# Statuses worth analyzing. (Pending / under contract / sold are not.)
OPEN_STATUSES = {"active", "coming soon"}

# Red-flag thresholds.
FLIP_WINDOW_DAYS = 365        # ATTOM's flip definition: sold again within 12 months of the earlier sale
FHA_NO_LOAN_DAYS = 90         # 24 CFR 203.37a: no FHA loan if the seller owned it 90 days or less
FHA_REVIEW_DAYS = 180         # 91-180 days: second appraisal if the price is up 100%+


def kind_and_units(l) -> tuple[str, int]:
    """('single_family' | 'multifamily' | 'other', units) from whatever the listing has so far."""
    units = (l.extra.get("detail") or {}).get("units")
    sub = (l.property_subtype or "").lower()
    if l.property_type == "ResidentialIncome" or sub in {"duplex", "triplex", "quadruplex"}:
        n = int(units) if units else {"duplex": 2, "triplex": 3, "quadruplex": 4}.get(sub, 0)
        return "multifamily", n
    if sub == "singlefamilyresidence":
        return "single_family", 1
    return "other", int(units) if units else 1


def drop_reasons(l, max_dom: int = MAX_DAYS_ON_MARKET) -> tuple[str, int, list[str]]:
    """Why a listing fails your rules, using only search-row data (no page load needed).
    Returns (kind, units, reasons); empty reasons means it passes."""
    kind, units = kind_and_units(l)
    reasons: list[str] = []
    if (l.status or "").lower().replace(" ", "") not in {s.replace(" ", "") for s in OPEN_STATUSES}:
        reasons.append(f"status is {l.status}")
    if l.days_on_market is not None and l.days_on_market > max_dom:
        reasons.append(f"{l.days_on_market} days on market (limit {max_dom})")
    if kind == "single_family":
        if l.price and l.price > SINGLE_FAMILY_MAX_PRICE:
            reasons.append(f"price ${l.price:,.0f} over ${SINGLE_FAMILY_MAX_PRICE:,}")
    elif kind == "multifamily":
        lo, hi = MULTIFAMILY_UNITS
        if units and not lo <= units <= hi:
            reasons.append(f"{units} units (need {lo}-{hi})")
        elif not units and l.extra.get("detail") is not None:   # page opened and still no count
            reasons.append("unit count unknown")
        if l.price and l.price > MULTIFAMILY_MAX_PRICE:
            reasons.append(f"price ${l.price:,.0f} over ${MULTIFAMILY_MAX_PRICE:,}")
    else:
        reasons.append(f"property type {l.property_subtype or l.property_type} not in scope")
    return kind, units, reasons


# --- where every rule comes from -------------------------------------------------------------
# One row per check. `origin` says who decided it; `source` is a citation or "none"; `verified`
# says what has actually been checked. `uv run rules` prints this table next to what the data shows.

from dataclasses import dataclass

NOTION_PLAN = "your Notion plan, Rules section (Real Estate Investing Agent page)"
NOTION_IDEAS = "your Notion 'Agent Ideas + Planning' page"
FHA_FLIP = "https://www.law.cornell.edu/cfr/text/24/203.37a"
FORECLOSURE_WORDS = ("FORECLOS",)   # the county labels these "FORECLOSURE DEED" (seen in 8 of 21 records)


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str        # drop = removes the listing; flag = warning to check; signal = possible upside
    what: str
    setting: str
    origin: str
    source: str
    verified: str


RULES = [
    Rule("price_single_family", "drop", "Single-family asking price too high", f"over ${SINGLE_FAMILY_MAX_PRICE:,}",
         NOTION_PLAN, "none needed (your budget)", "it is your own rule; code matches the Notion text"),
    Rule("price_multifamily", "drop", "2-4 unit asking price too high", f"over ${MULTIFAMILY_MAX_PRICE:,}",
         NOTION_PLAN, "none needed (your budget)", "it is your own rule; code matches the Notion text"),
    Rule("units", "drop", "Multifamily outside 2-4 units", "2 to 4 units only",
         NOTION_PLAN + " (reason given there: 5+ is a commercial loan, 20-25% down)", "none cited in the plan",
         "your rule; the commercial-loan reason is not independently checked"),
    Rule("freshness", "drop", "Listing up too long", f"over {MAX_DAYS_ON_MARKET} days on market",
         NOTION_PLAN + " (Freshness)", "none needed", "your own rule; the 30 is yours"),
    Rule("status", "drop", "Not for sale right now", "only Active or Coming Soon",
         "my addition (not in your Notion rules)", "none; a pending or sold listing cannot be bought",
         "plain logic; no number involved"),
    Rule("flip", "flag", "Recently bought, now listed far higher",
         f"seller bought (last sale with a price) within {FLIP_WINDOW_DAYS} days; the markup is shown, not used as a cutoff",
         f"idea from {NOTION_IDEAS} ('foreclosure-then-flip history'); the 12 months is ATTOM's industry definition",
         f"ATTOM Home Flipping Report: a flip is an arm's-length resale within 12 months of the earlier sale "
         f"(https://www.attomdata.com/news/market-trends/home-flipping/). Gross profit = resale minus purchase price. "
         f"Also noted in the flag: FHA won't lend on a resale within {FHA_NO_LOAN_DAYS} days, and wants a second "
         f"appraisal at {FHA_NO_LOAN_DAYS + 1}-{FHA_REVIEW_DAYS} days if the price is up 100%+ ({FHA_FLIP}); FHA buyers only",
         "the 12-month window is backed. The listing price stands in for the resale price, so the markup is an "
         "estimate until it sells; a transfer with no price (e.g. quit claim) is skipped"),
    Rule("foreclosure", "flag", "A foreclosure deed anywhere in the sale history", "deed type contains FORECLOS",
         f"idea from {NOTION_IDEAS} (the 89 Ollie St example)",
         "the county's own deed type for each sale (CoreLogic field sevaxShistDocumentType)",
         "WORKS: 'FORECLOSURE DEED' appears in the history of 8 of the 21 records. My first version only "
         "looked at the latest deed, so it found none. Age is shown because 2006-2010 foreclosures are old news"),
    Rule("county_mismatch", "flag", "MLS and county disagree on the unit count",
         "single-family on MLS but county says 2+ family (and the reverse)",
         f"idea from {NOTION_IDEAS} ('listing vs county record')", "the county record itself (CoreLogic public record)",
         "Fulton works and agrees with the land-use code on all 21 records seen. DeKalb cannot be checked: its "
         "county use is always 'RESIDENTIAL-R3' (DeKalb's own parcel layer shows class R3 for all 11 we looked up)"),
    Rule("price_cut", "signal", "Price was lowered", "any reduction from the previous list price",
         f"idea from {NOTION_IDEAS} ('motivated-seller signals'). It is a possible upside, not a red flag",
         "none", "read straight from the listing's previous price; not tested against price history"),
    Rule("no_county_record", "flag", "No county record loaded", "record missing",
         "my addition", "none", "plain logic"),
]


def main() -> None:
    import json
    import re
    from collections import Counter
    from pathlib import Path

    print("RULES AND WHERE THEY COME FROM\n")
    for r in RULES:
        print(f"[{r.kind.upper():6}] {r.id}: {r.what}")
        print(f"         setting : {r.setting}")
        print(f"         origin  : {r.origin}")
        print(f"         source  : {r.source}")
        print(f"         checked : {r.verified}\n")

    path = Path(__file__).parent.parent / "data" / "details.jsonl"
    if path.exists():
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        print(f"WHAT THE {len(rows)} COUNTY RECORDS SO FAR SHOW\n")
        deeds = Counter(s.get("deed") for r in rows
                        for s in (r["extra"].get("public_record") or {}).get("sale_history") or [])
        print("deed types across every recorded sale:")
        for k, v in deeds.most_common():
            print(f"   {v:>3}  {k}")
        pairs = Counter()
        for r in rows:
            pr = r["extra"].get("public_record") or {}
            m = re.search(r'"universalLandUse": ?"(\d+)"', json.dumps((r.get("raw") or {}).get("public_record") or {}))
            pairs[(pr.get("county"), pr.get("county_use"), m.group(1) if m else None)] += 1
        print("county, county use, land-use code:")
        for k, v in pairs.items():
            print(f"   {v:>3}  {k}")
        print("\nIf a foreclosure-type deed shows up above that the foreclosure rule would not catch,")
        print("add its words to FORECLOSURE_WORDS in agent/rules.py.")


if __name__ == "__main__":
    main()
