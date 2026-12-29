"""Check agent/analysis/underwrite.py against the live calculator.net, year by year.

Runs a few scenarios through the real calculator in a headless browser and
compares every row of its yearly table plus the headline numbers.

Usage:
    uv run verify-underwrite
"""
import re
import sys
from dataclasses import replace

from playwright.sync_api import sync_playwright

from agent.analysis.underwrite import Assumptions, Deal, underwrite

URL = "https://www.calculator.net/rental-property-calculator.html"

# (name, deal, assumptions). Scenario 1 is your real defaults.
SCENARIOS = [
    ("your defaults, $400k, rent $2,800",
     Deal(400_000, 2_800, 6_297.60, 3_400),
     Assumptions(pmi_pct=0)),
    ("positive cash flow, mgmt + HOA + other, 15-yr loan, 10-yr hold",
     Deal(350_000, 4_200, 5_100, 2_900, annual_hoa=1_200, annual_other=600),
     Assumptions(down_pct=20, rate_pct=7.0, term_years=15, closing_pct=2.5,
                 vacancy_pct=5, maintenance_pct_of_price=0.8, management_pct=8,
                 rent_growth_pct=4, expense_growth_pct=2.5, appreciation_pct=2,
                 hold_years=10, sell_cost_pct=6, pmi_pct=0)),
    ("duplex, 10% sell cost, 30-yr hold",
     Deal(550_000, 4_600, 8_650, 5_060),
     Assumptions(sell_cost_pct=10, pmi_pct=0)),
]


def money(s: str) -> float:
    return float(s.replace("$", "").replace(",", "").replace("%", "").replace("per year", "").strip())


def run_calculator(page, deal: Deal, a: Assumptions) -> dict:
    page.goto(URL)
    page.check("input[name=cuseloan][value=yes]")
    page.check("input[name=cneedrepair][value=no]")
    page.check("input[name=cknowsellprice][value=no]")
    fields = {
        "cprice": deal.price, "cdownpayment": a.down_pct, "cinterest": a.rate_pct,
        "cloanterm": a.term_years, "cothercost": deal.price * a.closing_pct / 100,
        "ctax": deal.annual_tax, "ctaxincrease": a.expense_growth_pct,
        "cinsurance": deal.annual_insurance, "cinsuranceincrease": a.expense_growth_pct,
        "choa": deal.annual_hoa, "choaincrease": a.expense_growth_pct,
        "cmaintenance": deal.price * a.maintenance_pct_of_price / 100,
        "cmaintenanceincrease": a.expense_growth_pct,
        "cother": deal.annual_other, "cotherincrease": a.expense_growth_pct,
        "crent": deal.monthly_rent, "crentincrease": a.rent_growth_pct,
        "cotherincome": 0, "cotherincomeincrease": a.rent_growth_pct,
        "cvacancy": a.vacancy_pct, "cmanagement": a.management_pct,
        "cappreciation": a.appreciation_pct, "cholding": a.hold_years,
        "csellcost": a.sell_cost_pct,
    }
    for name, value in fields.items():
        page.fill(f"input[name={name}]", str(value))
    page.click("input[name=x]")
    page.wait_for_load_state()
    text = page.inner_text("#content")

    def headline(label: str) -> float:
        return money(re.search(rf"{re.escape(label)}:\t([^\n]+)", text).group(1))

    rows = []
    for line in text.splitlines():
        m = re.match(r"^(\d+)\.\t(.+)$", line)
        if m:
            cells = m.group(2).split("\t")
            rows.append({
                "year": int(m.group(1)),
                "income": money(cells[0]), "mortgage": money(cells[1]),
                "expenses": money(cells[2]), "cash_flow": money(cells[3]),
                "equity": money(cells[5]), "net_sale": money(cells[6]),
                "irr": None if cells[7].strip() == "NA" else money(cells[7]),
            })
    return {
        "irr": headline("Return (IRR)"),
        "total_profit": headline("Total Profit when Sold"),
        "cash_on_cash": headline("Cash on Cash Return"),
        "cap_rate": headline("Capitalization Rate"),
        "rows": rows,
    }


def compare(name: str, deal: Deal, a: Assumptions, calc: dict) -> list[str]:
    mine = underwrite(deal, a)
    problems: list[str] = []

    def check(label: str, got: float, want: float, tol: float) -> None:
        if abs(got - want) > tol:
            problems.append(f"{label}: ours {got:,.4f} vs calculator {want:,.4f}")

    check("IRR %", (mine.irr or 0) * 100, calc["irr"], 0.006)
    check("total profit", mine.total_profit, calc["total_profit"], 0.01)
    check("cash on cash %", mine.cash_on_cash * 100, calc["cash_on_cash"], 0.006)
    check("cap rate %", mine.cap_rate * 100, calc["cap_rate"], 0.006)
    if len(mine.years) != len(calc["rows"]):
        problems.append(f"year count: ours {len(mine.years)} vs calculator {len(calc['rows'])}")
    for y, row in zip(mine.years, calc["rows"]):
        t = f"year {y.year}"
        check(f"{t} income", y.income, row["income"], 1)
        check(f"{t} mortgage", y.mortgage, row["mortgage"], 1)
        check(f"{t} expenses", y.expenses, row["expenses"], 1)
        check(f"{t} equity", y.equity, row["equity"], 1)
        check(f"{t} net sale", y.net_sale, row["net_sale"], 1)
        # The calculator folds the sale proceeds into the final year's cash flow column.
        want_cf = row["cash_flow"] - (y.net_sale if y.year == len(mine.years) else 0)
        check(f"{t} cash flow", y.cash_flow, want_cf, 1.5)
        if row["irr"] is None:
            if y.irr is not None:
                problems.append(f"{t} IRR: ours {y.irr:.4%} vs calculator NA")
        elif y.irr is None:
            problems.append(f"{t} IRR: ours None vs calculator {row['irr']}%")
        else:
            check(f"{t} IRR %", y.irr * 100, row["irr"], 0.006)
    return problems


def check_pmi() -> list[str]:
    """The calculator has no mortgage-insurance line, so check ours on its own terms."""
    problems: list[str] = []
    deal, a = Deal(400_000, 2_800, 6_385, 3_280), Assumptions()
    on, off = underwrite(deal, a), underwrite(deal, replace(a, pmi_pct=0))

    # 1. PMI is the only difference between the two runs, year by year.
    for y_on, y_off in zip(on.years, off.years):
        if abs((y_off.cash_flow - y_on.cash_flow) - y_on.pmi) > 0.01:
            problems.append(f"year {y_on.year}: cash flow gap != PMI paid")

    # 2. Independent month-by-month amortization: PMI months = months balance > 80% of price.
    loan = deal.price * (1 - a.down_pct / 100)
    r, n = a.rate_pct / 100 / 12, a.term_years * 12
    pay = loan * r / (1 - (1 + r) ** -n)
    bal, months = loan, 0
    for _ in range(n):
        if bal > deal.price * a.pmi_cancel_ltv_pct / 100:
            months += 1
        bal -= pay - bal * r
    want = loan * a.pmi_pct / 100 / 12 * months
    got = sum(y.pmi for y in on.years)
    if abs(got - want) > 0.01:
        problems.append(f"total PMI: ours {got:,.2f} vs independent {want:,.2f}")

    # 3. 20% down or more: no PMI at all.
    if any(y.pmi for y in underwrite(deal, replace(a, down_pct=20)).years):
        problems.append("PMI charged on a 20%-down loan")
    return problems


def main() -> None:
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        for name, deal, a in SCENARIOS:
            calc = run_calculator(page, deal, a)
            problems = compare(name, deal, a, calc)
            n = len(calc["rows"])
            if problems:
                failed += 1
                print(f"FAIL  {name}")
                for line in problems[:15]:
                    print(f"        {line}")
            else:
                print(f"PASS  {name}  ({n} years, IRR {calc['irr']}%)")
        browser.close()
    problems = check_pmi()
    if problems:
        failed += 1
        print("FAIL  mortgage insurance (internal check)")
        for line in problems:
            print(f"        {line}")
    else:
        print("PASS  mortgage insurance (internal check: PMI-only difference, independent month count, none at 20% down)")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
