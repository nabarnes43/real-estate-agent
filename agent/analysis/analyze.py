"""Ranking and "what makes it work".

Ranking: highest IRR first (a better IRR beats an earlier break-even year); break-even year breaks ties.
"What makes it work": the max price and min rent at which the deal still has
break-even by year 5 and IRR above the S&P 500 benchmark (10.6%).
"""
from __future__ import annotations

from dataclasses import replace

from agent.analysis.underwrite import Assumptions, Deal, Result, underwrite

TARGET_BREAKEVEN_YEAR = 5
# [SOURCED] S&P 500 long-run nominal return with dividends since 1957: ~10.6%/yr
# (Damodaran / Shiller data via Snowball Analytics; Fidelity says ~10%; SmartAsset 10.7% through Nov 2026).
TARGET_IRR = 0.106


def rank_values(irr: float | None, breakeven_year: int | None) -> tuple:
    """Sort ascending: higher IRR first (to 0.1%, so a rounding-level gap is a tie), then earlier break-even (never = last)."""
    return (-round(irr if irr is not None else -1.0, 3), breakeven_year if breakeven_year is not None else 10_000)


def rank_key(result: Result) -> tuple:
    return rank_values(result.irr, result.breakeven_year)


def meets_target(result: Result) -> bool:
    return (
        result.breakeven_year is not None
        and result.breakeven_year <= TARGET_BREAKEVEN_YEAR
        and result.irr is not None
        and result.irr > TARGET_IRR
    )


def min_rent(deal: Deal, a: Assumptions) -> float | None:
    """Lowest monthly rent that meets the target at this price (None if rent > 10x asking)."""
    lo, hi = 0.0, max(deal.monthly_rent, 1.0) * 10
    if not meets_target(underwrite(replace(deal, monthly_rent=hi), a)):
        return None
    for _ in range(40):
        mid = (lo + hi) / 2
        if meets_target(underwrite(replace(deal, monthly_rent=mid), a)):
            hi = mid
        else:
            lo = mid
    return hi


def max_price(deal: Deal, a: Assumptions) -> float | None:
    """Highest price that meets the target at this rent. Tax and insurance scale with price."""
    tax_rate = deal.annual_tax / deal.price
    ins_rate = deal.annual_insurance / deal.price

    def at(price: float) -> Result:
        return underwrite(
            replace(deal, price=price, annual_tax=price * tax_rate, annual_insurance=price * ins_rate), a
        )

    lo, hi = deal.price * 0.2, deal.price * 2
    if not meets_target(at(lo)):
        return None
    for _ in range(40):
        mid = (lo + hi) / 2
        if meets_target(at(mid)):
            lo = mid
        else:
            hi = mid
    return lo
