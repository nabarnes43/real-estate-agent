"""What is possible in the zone? How often does a house with a base cost at or under a target come up?

"Base cost" = the monthly cost of owning the house alone, before any rent comes in: mortgage + mortgage insurance + property
tax + home insurance + upkeep, with the same assumptions as the ranking (5% down, 7.21%, 1% PMI, 1% upkeep; agent/analysis).
Utilities, internet and pet fees are left out, the same as the apartment's base rent it is compared with.

The history is the sold listings saved by `uv run comps` (data/comps_history.jsonl): every house that sold in your neighborhoods
within the same buy box as the live search (2+ bed, 2+ bath, house price cap). Each is costed at its sale price. Property tax
uses the higher of the two Atlanta rates (DeKalb 43.5 mills vs Fulton 40.9), so the answer errs on the cautious side.

Usage:
    uv run afford              # target = your apartment's base rent from data/profile.json
    uv run afford --target 3000
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from datetime import date

from agent.analysis import costs
from agent.analysis.underwrite import Assumptions, Deal, underwrite
from agent.config import DATA_DIR


def base_cost(price: float, upkeep: bool = True) -> float:
    """Monthly cost of owning a house bought at `price`, alone, year 1."""
    a = Assumptions()
    if not upkeep:
        a = Assumptions(maintenance_pct_of_price=0.0)
    tax = max(costs.annual_tax(price, "atlanta", "dekalb")[0], costs.annual_tax(price, "atlanta", "fulton")[0])
    y1 = underwrite(Deal(price=price, monthly_rent=0.0, annual_tax=tax, annual_insurance=costs.annual_insurance(price)), a).years[0]
    return (y1.mortgage + y1.expenses + y1.pmi) / 12


def max_price(target: float, upkeep: bool = True) -> float:
    lo, hi = 50_000.0, 2_000_000.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if base_cost(mid, upkeep) <= target else (lo, mid)
    return lo


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--target", type=float, help="monthly base cost to stay under (default: your apartment's base rent)")
    args = ap.parse_args()
    target = args.target
    if target is None:
        prof = json.loads((DATA_DIR / "profile.json").read_text())
        target = prof.get("apartment_total") or 3000.0

    hist = [json.loads(x) for x in (DATA_DIR / "comps_history.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    from agent.areas import load_area
    area = load_area()
    rows = []
    for r in hist:
        t = area.tag(r["lat"], r["lon"])
        if t and t["selected"]:
            rows.append(dict(r, hood=t["neighborhood"]))
    first, last = min(r["closed"] for r in rows), max(r["closed"] for r in rows)
    months = max((date.fromisoformat(last) - date.fromisoformat(first)).days / 30.44, 1)

    p_all, p_no = max_price(target), max_price(target, upkeep=False)
    print(f"Target base cost: ${target:,.0f}/month (alone, before any rent, no utilities).")
    print(f"That buys a house up to about ${p_all:,.0f} with 1% a year upkeep counted, or ${p_no:,.0f} if you leave upkeep out.")
    print(f"  (at ${p_all:,.0f}: mortgage+PMI, tax and insurance, upkeep come to ${base_cost(p_all):,.0f}; the model's tax uses the higher Atlanta rate)")
    print()
    ok = [r for r in rows if base_cost(r["close_price"]) <= target]
    ok_no = [r for r in rows if base_cost(r["close_price"], upkeep=False) <= target]
    n = len(rows)
    print(f"History: {n} houses sold in your neighborhoods ({first} to {last}, {months:.1f} months), 2+ bed / 2+ bath, up to the price cap.")
    print(f"  at or under ${target:,.0f} with upkeep counted: {len(ok)} of {n} ({len(ok) / n:.0%}); about {len(ok) / months:.1f} a month")
    print(f"  at or under ${target:,.0f} leaving upkeep out:   {len(ok_no)} of {n} ({len(ok_no) / n:.0%}); about {len(ok_no) / months:.1f} a month")
    med = statistics.median(r["close_price"] for r in rows)
    print(f"  median sale price ${med:,.0f} (base cost ${base_cost(med):,.0f}/month)")
    print()
    print("Sales that qualified, by size and month (sale price):")
    by_m = Counter(r["closed"][:7] for r in ok)
    allm = Counter(r["closed"][:7] for r in rows)
    for m in sorted(allm):
        print(f"  {m}: {by_m.get(m, 0)} of {allm[m]}")
    big = [r for r in ok if (r.get("beds") or 0) >= 3]
    print(f"  of the qualifying sales, {len(big)} had 3+ bedrooms and {len(ok) - len(big)} had 2")
    print()
    print("By neighborhood (qualifying / all sales):")
    hoods = Counter(r["hood"] for r in rows)
    qual = Counter(r["hood"] for r in ok)
    for h, c in sorted(hoods.items(), key=lambda kv: -qual.get(kv[0], 0)):
        if qual.get(h):
            ps = sorted(r["close_price"] for r in ok if r["hood"] == h)
            print(f"  {h:<26}{qual[h]:>3} of {c:<3} sale prices ${ps[0]:,.0f} to ${ps[-1]:,.0f}")
    print()
    rate = len(ok) / months
    import math
    for days, label in ((7, "in any given week"), (30, "in any given month"), (90, "in any three months")):
        lam = rate * days / 30.44
        print(f"Chance at least one qualifying house sells {label}: {1 - math.exp(-lam):.0%}  (assumes sales arrive at random at the average rate)")
    print()
    left = [r for r in rows if r["closed"] >= "2026-11-01" and base_cost(r["close_price"]) <= target]
    print(f"Qualifying sales in the last two months: {len(left)}")


if __name__ == "__main__":
    main()
