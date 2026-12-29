"""Rental property underwriting: a Python port of calculator.net's Rental Property
Calculator (https://www.calculator.net/rental-property-calculator.html).

Pure functions, no I/O. `uv run verify-underwrite` checks this against the live
calculator on several scenarios, year by year.

How it works (all confirmed against the calculator):
  - Loan = price - down payment. Closing costs (a % of price) are paid in cash, not financed.
  - Cash invested at the start = down payment + closing costs.
  - Rent, taxes, insurance, maintenance etc. start at their year-1 amounts and
    grow every year (rent at rent_growth, expenses at expense_growth).
  - Vacancy comes off rent only. Management fee is a % of rent after vacancy.
  - Property value grows at `appreciation` per year (year 1 value = price * (1+g)).
  - Selling at the end of year t: value_t * (1 - sell_cost) - loan balance.
  - Mortgage insurance (pmi_pct of the original loan) is charged monthly until the balance falls to
    pmi_cancel_ltv_pct of the original price. The calculator has no such line, so it is modeled separately
    (verified internally, not against calculator.net).
  - IRR for year t = IRR of [-cash invested, CF1 .. CF(t-1), CF(t) + net sale].
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Assumptions:
    """Defaults for a buyer in your position. Percentages are plain numbers: 5 means 5%.

    Status tags: [LETTER] your Feb 10, 2026 pre-approval | [PRIMARY] read from the
    publisher's own data | [SECONDARY] via a summary page, confirm on the original |
    [CALC] calculator.net's own default. Full list with links: README "Where the numbers come from".
    """

    # [LETTER] $24,500 down on $490,000 = 5.0%; conventional 30-yr fixed, 4-family primary residence.
    down_pct: float = 5.0
    term_years: int = 30
    # [PRIMARY] Freddie Mac PMMS, 30-yr fixed, 7.21% as of Dec 24, 2026 (freddiemac.com/pmms).
    # PMMS assumes 20% down and strong credit, so a 5%-down 4-unit loan can price higher.
    # Your letter states no rate; replace with the rate on a real 2027 pre-approval.
    rate_pct: float = 7.21
    # [SECONDARY] Georgia buyer closing costs: 3-4% (HomeLight), 2-5% (Redfin). See costs.py.
    closing_pct: float = 3.0
    # [PRIMARY] Census Housing Vacancy Survey, Q3 2026 release (Oct 28, 2026): rental vacancy South 9.2%, US 7.6%.
    vacancy_pct: float = 9.2
    # [SECONDARY] landlord guides: ~1% of value/yr is the common baseline. Cross-check [PRIMARY]: Census 2024
    # Rental Housing Finance Survey puts ALL operating costs of 2-4 unit properties near 2.8% of value;
    # this model's total (tax + insurance + maintenance) runs ~3.4%, i.e. more conservative.
    maintenance_pct_of_price: float = 1.0
    management_pct: float = 0.0           # you self-manage
    # [PRIMARY] BLS CPI "rent of primary residence" (series CUUR0000SEHA, API read directly), Nov to Nov:
    # 20 years 3.47%/yr, 30 years 3.45%/yr (the last 12 months 3.03%, the last 10 years 4.14%). A long-run average.
    rent_growth_pct: float = 3.5
    # What grows is mostly property tax, home insurance and upkeep, so each is checked on its own:
    #  - Upkeep tracks general prices. [PRIMARY] BLS CPI all items (CUUR0000SA0): 20 years 2.59%/yr, 30 years 2.53%/yr
    #    (last 10 years 3.37%, last 12 months 3.68%).
    #  - Property tax on a homestead (you live there) is held down: [SECONDARY, press reports] Fulton County has capped
    #    the yearly rise in a homestead's assessed value at 3% (or inflation, whichever is better for the owner) for about
    #    20 years, and Georgia HB 581 (2024) adds an inflation cap where the local government did not opt out. Millage
    #    changes come on top: Fulton held its general rate at 8.87 mills through 2025. Atlanta Public Schools is reported to
    #    have opted out of HB 581, so the school part may rise faster.
    #  - Home insurance has run far hotter: [SECONDARY] NAIC average Georgia HO-3 premium $1,655 (2022) to $1,828 (2023),
    #    +10.5%; LendingTree: Georgia +40.2% from 2020 to 2025 (about 7%/yr). [PRIMARY-ish] GAO: US average premium +3%/yr
    #    after inflation over 2019-2024. That spike is unlikely to last 30 years, but it is real now.
    # In this model's own numbers tax is ~48% of those costs, insurance ~24%, upkeep ~28%. Tax 3.0 / insurance 5-7 /
    # upkeep 2.6 weights to about 3.4-3.8%, so 3.0% is on the kind side of the evidence: the user chose it knowingly.
    # Try 3.5 to see the downside.
    expense_growth_pct: float = 3.0
    # [PRIMARY] FHFA house price index, Atlanta metro, through Q3 2026: 3.9%/yr over 40 years
    # (3.8% over 20, 4.3% over 30). Last 10 years 7.5% (boom), last 12 months 1.0%.
    appreciation_pct: float = 3.9
    hold_years: int = 30
    sell_cost_pct: float = 8.0            # [CALC] calculator.net's default
    # Mortgage insurance (conventional loan under 20% down). [SECONDARY] Fannie Mae: typically 0.58%-1.86%
    # of the loan per year (2022), range 0.2%-2%, by credit score and down payment. 1.0% is a cautious
    # mid-range pick for 95% LTV; get a real quote from your lender.
    pmi_pct: float = 1.0                  # per year, % of the ORIGINAL loan
    # [PRIMARY] Homeowners Protection Act: you may request removal at 80% of original value
    # (automatic at 78%). 80% is the cautious choice (consumerfinance.gov, fdic.gov).
    pmi_cancel_ltv_pct: float = 80.0


@dataclass(frozen=True)
class Deal:
    price: float
    monthly_rent: float
    annual_tax: float
    annual_insurance: float
    annual_hoa: float = 0.0
    annual_other: float = 0.0


@dataclass
class Year:
    year: int
    income: float          # rent after vacancy and management
    mortgage: float
    expenses: float        # tax + insurance + hoa + maintenance + other
    pmi: float             # mortgage insurance paid this year
    cash_flow: float       # income - mortgage - expenses - pmi (no sale)
    equity: float          # value - loan balance, at year end
    net_sale: float        # cash in hand if sold at year end
    irr: float | None      # IRR if sold at year end (None when undefined)


@dataclass
class Result:
    cash_invested: float
    years: list[Year]
    irr: float | None             # IRR over the full hold
    total_profit: float           # all cash flows + net sale - cash invested
    cash_on_cash: float           # total_profit / cash_invested (a ratio, 21.2 = 2,120%)
    cap_rate: float               # year-1 NOI / price
    first_year_cash_flow: float
    breakeven_year: int | None    # first year with positive cash flow (no sale)

    @property
    def total_cash_flow(self) -> float:
        return sum(y.cash_flow for y in self.years)


def monthly_payment(loan: float, rate_pct: float, term_years: int) -> float:
    n = term_years * 12
    r = rate_pct / 100 / 12
    if loan <= 0:
        return 0.0
    if r == 0:
        return loan / n
    return loan * r / (1 - (1 + r) ** -n)


def loan_balance(loan: float, rate_pct: float, term_years: int, months_paid: int) -> float:
    n = term_years * 12
    r = rate_pct / 100 / 12
    if loan <= 0 or months_paid >= n:
        return 0.0
    if r == 0:
        return loan * (1 - months_paid / n)
    pay = monthly_payment(loan, rate_pct, term_years)
    return loan * (1 + r) ** months_paid - pay * ((1 + r) ** months_paid - 1) / r


def irr(flows: list[float]) -> float | None:
    """Annual IRR of flows[0] (time 0) .. flows[n]. None if there is no sign change."""
    if not (any(f < 0 for f in flows) and any(f > 0 for f in flows)):
        return None

    def npv(rate: float) -> float:
        return sum(f / (1 + rate) ** i for i, f in enumerate(flows))

    lo, hi = -0.99, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def _pmi_for_year(price: float, loan: float, a: Assumptions, year: int) -> float:
    """Mortgage insurance for one year: pmi_pct of the original loan, charged monthly
    while the balance is above pmi_cancel_ltv_pct of the original price."""
    if a.pmi_pct <= 0 or loan <= 0:
        return 0.0
    limit = price * a.pmi_cancel_ltv_pct / 100
    months = 0
    for m in range((year - 1) * 12, year * 12):   # balance after m payments, before payment m+1
        if loan_balance(loan, a.rate_pct, a.term_years, m) > limit + 1e-9:
            months += 1
    return loan * a.pmi_pct / 100 / 12 * months


def underwrite(deal: Deal, a: Assumptions = Assumptions()) -> Result:
    down = deal.price * a.down_pct / 100
    loan = deal.price - down
    cash_invested = down + deal.price * a.closing_pct / 100
    annual_mortgage = monthly_payment(loan, a.rate_pct, a.term_years) * 12
    maintenance = deal.price * a.maintenance_pct_of_price / 100

    years: list[Year] = []
    cash_flows: list[float] = []
    for t in range(1, a.hold_years + 1):
        rent_f = (1 + a.rent_growth_pct / 100) ** (t - 1)
        exp_f = (1 + a.expense_growth_pct / 100) ** (t - 1)

        gross = deal.monthly_rent * 12 * rent_f
        after_vacancy = gross * (1 - a.vacancy_pct / 100)
        income = after_vacancy * (1 - a.management_pct / 100)
        expenses = (
            deal.annual_tax + deal.annual_insurance + deal.annual_hoa
            + maintenance + deal.annual_other
        ) * exp_f
        mortgage = annual_mortgage if t <= a.term_years else 0.0
        pmi = _pmi_for_year(deal.price, loan, a, t)
        cash_flow = income - mortgage - expenses - pmi

        value = deal.price * (1 + a.appreciation_pct / 100) ** t
        balance = loan_balance(loan, a.rate_pct, a.term_years, t * 12)
        equity = value - balance
        net_sale = value * (1 - a.sell_cost_pct / 100) - balance

        cash_flows.append(cash_flow)
        flows = [-cash_invested, *cash_flows[:-1], cash_flow + net_sale]
        years.append(Year(t, income, mortgage, expenses, pmi, cash_flow, equity, net_sale,
                          irr(flows)))

    last = years[-1]
    total_profit = sum(cash_flows) + last.net_sale - cash_invested
    y1 = years[0]
    noi = y1.income - y1.expenses
    breakeven = next((y.year for y in years if y.cash_flow > 0), None)

    return Result(
        cash_invested=cash_invested,
        years=years,
        irr=last.irr,
        total_profit=total_profit,
        cash_on_cash=total_profit / cash_invested,
        cap_rate=noi / deal.price,
        first_year_cash_flow=y1.cash_flow,
        breakeven_year=breakeven,
    )
