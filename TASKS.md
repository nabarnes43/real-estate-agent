# Tasks

Rules and naming are in [WORKING.md](WORKING.md). Rank 1 = next. Last updated 2026-12-29.

## Open

| Rank | Task | Why now | Done when | Status |
| --- | --- | --- | --- | --- |
| 1 | A5.1 Decide: how the live (Artifact) page stays current | The emails link a live page, but headless Claude cannot publish Artifacts, so it is refreshed by hand | The page is current every morning without anyone doing anything, or we decide a manual refresh is fine | Open, needs the owner's call (see note below) |
| 2 | A1.1 Build: Google Routes key for the 5 PM drive | The drive column shows free-flow "(no traffic)" until a key exists | `uv run rank` shows "X min at 5 PM (Y without traffic)" | Blocked: needs a Google sign-in at the PC (project Community Hazard Watch) |
| 3 | A0.1 Check: west-side IRRs look too good (best 119.9%) | Headline numbers in the west email may be driven by bad RentCast rents on cheap houses | The top west rows have a rent we trust, or are flagged | Open |
| 4 | A7 Story: the most each lender will lend at 5% down, and what every down payment, points and closing-cost option looks like | Rate (assumed 7.21%) and PMI (assumed 1.0%) drive every cost in the model, and the February approval is stale: at today's rates the same payment buys about 11% less house | For each lender: the maximum price at 5% down, plus a table of options (down payment, rate and points, PMI, closing costs, cash to close); the model uses the best one with its source | Open, needs quotes from you (see Story A7 below) |
| 5 | A0.2 Build: model the homestead exemption from year 2 (a footnote on both pages says it for now; worth ~$98/mo and about 1 point of IRR at most) | Fulton County's own 2026 guide (fultonassessor.org, updated 1/7/26): owners who live in the house on January 1 get $30,000 off assessed value for county tax, and in the City of Atlanta $30,000 off city and city school tax (and $2,000 off the county school tax outside the city); apply by April 1, so a buyer closing after January 1 gets none in year one. At Atlanta-district millage (county ops 8.87 + bonds 0.20 + city 9.79 + APS 20.5 = 39.36, a secondary source) that is about $1,175 a year (about $98/mo) off from year 2. DeKalb not looked up | Confirm the millage split with the Fulton tax commissioner, look up DeKalb's amounts, then model tax with no exemption in year 1 and the exemption from year 2 in `underwrite.py` | Open, low priority: do it when a house you like sits on the IRR cutoff |
| 6 | A2.1 Decide: HUD Fair Market Rent cross-check for rents | A second source to catch bad RentCast rents (A0.1) | Owner says yes or no; if yes, rents show a HUD floor | Open, needs the owner's call |
| 7 | A4.1 Build: per-property detail pages | One page per listing with every calculated value; tables build from them | A listing page opens from the table with all its numbers | Open |
| 8 | A4.2 Build: a demo from aggregated data | A "cool to show later" version that contains no MLS rows (the repo is public) | A page built only from neighborhood totals, no addresses or listing data | Open |


## Story A7: The most they would lend at 5% down, and what each option looks like

**Goal.** Find out, lender by lender, the most house you can get at 5% down. Then see what that loan looks like at other down payments, with and without points, and what the closing costs and cash to close are in each case. The model then uses a real rate and real PMI instead of our assumed 7.21% and 1.0%.

**What we want to see (per lender):**
1. The maximum price at 5% down, and the loan, rate and monthly payment behind it.
2. The same loan at 10% and 20% down: rate, PMI per month (0 at 20%), payment.
3. For each of those, a rate with points and a rate with a lender credit.
4. Closing costs split into lender fees, third-party fees and prepaid tax and insurance, and the total cash to close.

**Where each piece comes from (general practice; confirm with each lender):**
- **The maximum price** comes from the pre-approval. It depends on your income, debts, credit score and cash, and the letter states a loan or price limit.
- **Closing costs** are not on the pre-approval letter itself. Lenders will usually give an estimated closing-cost and cash-to-close sheet for a price and down payment before a pre-approval if you ask for a rate quote or scenario ("what would it look like at $400,000 with 5, 10 and 20% down").
- **The official Loan Estimate** is a form lenders must send within three business days after a formal application, and that needs a specific property address. So it comes when you are looking at a house, not before. Until then, the scenario sheet is what you compare.

**Ask each lender for:** a pre-approval at 5% down with the maximum price, and a written scenario sheet for the same borrower at $400,000 with 5%, 10% and 20% down, each with and without points, showing the cost lines above. Also ask what credit score they used, and when the quote expires.

**Lenders to start with:** the ones already in your Notion rates table, plus one more. Fill the answers into `data/lender_quotes.csv` (kept out of git, because it holds your personal numbers).

**Done when:** every lender has its rows in the sheet, the best option is in the model with the lender named as the source, and a current pre-approval letter is in hand.

## Done

| Task | Done | Notes |
| --- | --- | --- |
| A3.1 Build: separate west-side pipeline (SW + NW Atlanta) | 2026-12-29 | `uv run report --west`, own tracker, own daily email |
| A3.2 Build: west map | 2026-12-29 | Same map code as the east page, zoned Northwest / Southwest |
| A6.1 Build: frozen header and # / Address columns, decision columns first | 2026-12-29 | Column order: price, IRR, what you pay, vs your rent now come right after the address |
| A6.2 Build: OneHome's own monthly estimate beside ours (table column and email cards) | 2026-12-29 | `uv run oh-estimate`, runs daily; gap for 1888 Conrad Ave split step by step: 20% vs 5% down, rate, PMI, insurance, upkeep |
| A3.3 Build: a "Zone - West (auto)" OneHome saved search | 2026-12-29 | `uv run sync-searches` now keeps three; idempotent |
| A8.1 Build: OneHome Dislikes drop houses out automatically | 2026-12-29 | `uv run sentiment`, runs daily; `uv run skip` still works by address |
| A3.4 Build: east and west pages and emails share one template | 2026-12-29 | `rank_report.html`, `digest_stage` with `--west` |
| A4.3 Build: daily archive of every stage file, tracker history, comps | 2026-12-29 | `uv run archive`; full sold rows kept in `*comps_history.jsonl` |
| A2.2 Build: affordability tables (east vs west, $3,000 / $3,500 / $4,000) | 2026-12-29 | `uv run afford --save` writes `data/afford_*.csv` |
| A1.2 Build: daily email with the page attached, 5 PM drive, area comps | 2026-12-28 | `scripts/daily_run.ps1` |
| A1.3 Build: saved OneHome searches kept in step with the zone | 2026-12-28 | `uv run sync-searches` |

## Note on A5.1 (the live page)

Headless `claude -p` (what the daily job uses) has no Artifact tool, so it cannot publish the live page. Options:
1. **Keep it by hand.** The email links the live page and says when it was last refreshed; the attached file is always today's. Ask Claude in a session to "refresh the pages" and it republishes both.
2. **Host an encrypted copy** (for example on Vercel): the daily job encrypts the page with a passphrase and uploads it; the link opens a prompt, decrypts in your browser. Fully automatic, but it puts an encrypted copy of MLS data on a public host, so it is your call.
3. **Open the attachment**: on a phone, tap the .html in Gmail and choose Chrome.
