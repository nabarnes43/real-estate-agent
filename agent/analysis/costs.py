"""Property tax, insurance and closing-cost estimates, with where each number comes from.

Status tags:  [SOURCED] has a citation  |  [SECONDARY] sourced via a summary site,
confirm on the real bill  |  [YOURS] your own assumption, no outside source  |
[ESTIMATE] reasoned from sources, replace with real quotes when you have them.
"""
from __future__ import annotations

# --- Property tax ---------------------------------------------------------
# Georgia taxes 40% of fair market value (O.C.G.A. 48-5-7) [SOURCED: state law]
# and reassesses at sale, so we apply it to the purchase price, not the seller's bill.
ASSESSMENT_RATIO = 0.40

# Total millage = what the owner is billed (county + schools + city), in mills
# ($ per $1,000 of assessed value). Keyed by (city, county).
MILLAGE: dict[tuple[str, str], tuple[float, str]] = {
    # [SOURCED] DeKalb County Tax Commissioner, "2026 County, School, State and
    # City Millage Rates", revised 07/15/2026: dekalbtaxga.gov/form-doc/millage-rates-2025/
    # (sheet's own totals: Atlanta 43.506, Decatur 44.695, Unincorporated 44.090)
    ("atlanta", "dekalb"): (43.506, "DeKalb Tax Commissioner 2026"),
    ("decatur", "dekalb"): (44.695, "DeKalb Tax Commissioner 2026"),
    ("unincorporated", "dekalb"): (44.090, "DeKalb Tax Commissioner 2026"),
    # Fulton County Tax Commissioner's own millage table (fultoncountytaxes.org, read
    # 2026-12-26): total for the city of Atlanta is 40.940 for 2024 (31.900 city + schools,
    # 9.040 county), 40.950 for 2023. 2025 is not on that table yet; Fulton held its own
    # general rate flat at 8.87 for 2025 (fultoncountyga.gov), so 2024 is the best figure.
    # (An earlier secondary figure of 39.909 from property-tax.info was about 1 mill low.)
    ("atlanta", "fulton"): (40.940, "Fulton County Tax Commissioner millage table, 2024"),
}
# Used when the city/county isn't in the table. Flagged "assumed" in the output.
FALLBACK_KEY = ("atlanta", "fulton")
# Other DeKalb cities (Chamblee, Tucker, Doraville...) bill differently from
# unincorporated DeKalb; until added they use the unincorporated rate.


def millage_for(city: str | None, county: str | None) -> tuple[float, str, bool]:
    """Return (mills, source label, exact). exact=False means we fell back."""
    c = (city or "").strip().lower()
    k = (county or "").strip().lower().removesuffix(" county")
    if (c, k) in MILLAGE:
        mills, src = MILLAGE[(c, k)]
        return mills, src, True
    if k == "dekalb":
        mills, src = MILLAGE[("unincorporated", "dekalb")]
        return mills, src + " (unincorporated rate used for this city)", False
    mills, src = MILLAGE[FALLBACK_KEY]
    return mills, src + " (assumed: city/county not in table)", False


def annual_tax(price: float, city: str | None = None, county: str | None = None) -> tuple[float, str, bool]:
    """Return (annual tax, source label, exact)."""
    mills, src, exact = millage_for(city, county)
    return price * ASSESSMENT_RATIO * mills / 1000, src, exact


# --- Insurance --------------------------------------------------------------
# [SOURCED] Insure.com (updated May 27, 2025; Quadrant Information Services data):
# average Atlanta homeowners premium $2,468/yr for $300k dwelling coverage
# ($100k liability, $1,000 deductible) = 0.82% of coverage. This is a
# homeowners figure used as the proxy for a rental policy; coverage is rebuild
# cost rather than price, so treat it as a rough ceiling for ~$300k homes.
# insure.com/home-insurance/average-homeowners-insurance-cost-in-atlanta-ga/
INSURANCE_RATE = 0.0082
# [YOURS] Your rule: +25% for 2-4 units. No outside source; replace with real
# quotes (an open item in your Notion plan).
MULTI_UNIT_FACTOR = 1.25


def annual_insurance(price: float, units: int = 1) -> float:
    rate = INSURANCE_RATE * (MULTI_UNIT_FACTOR if 2 <= units <= 4 else 1.0)
    return price * rate


# --- Closing costs ------------------------------------------------------------
# [SOURCED, range] Buyer closing costs in Georgia: 3-4% of price (HomeLight,
# homelight.com/blog/buyer-how-much-are-closing-costs-in-ga/); 2-5% (Redfin,
# redfin.com/blog/how-much-are-closing-costs-in-georgia/). A lower 1.25% figure
# (LodeStar 2025 via Movoto) is the average financed-purchase quote and leaves out
# items an investor still pays (prepaids, escrow set-up). 3.0% is the low end of the
# common guideline and about what your old flat $17,236.68 was on a ~$550k deal.
CLOSING_PCT = 3.0
