# Real Estate Investing Agent

**What it is for.** I want to buy a 2-4 unit building or a house in Atlanta, live in one unit, and have it pay for itself.
Doing that by hand means reading every new listing: price, rent, taxes, insurance, the county record, whether the seller flipped it.
This tool does the reading every morning, ranks everything on one set of assumptions, and emails me what is new.
It finds and ranks; it does not buy and it does not guarantee. Rents are estimates, so verify anything it likes before making an offer.

**Notion**
- Story / pipeline plan: https://app.notion.com/p/Real-Estate-Investing-Agent-32b77694506b8040b6d1cdc55225df3b
- Ideas, plans, things learned: https://app.notion.com/p/Agent-Ideas-41b77694506b8016a46fff629067916b
- Code: https://github.com/nabarnes43/real-estate-agent (public: no MLS data, no keys, no sign-in state is ever committed)

## How it works

```
OneHome search (the zone) -> listing details + county record -> rules filter -> rent, tax, insurance
   -> underwrite (IRR, break-even, what I would pay each month) -> rank -> page + map -> daily email
```

1. **The zone.** One definition drives everything: the neighborhoods in `agent/areas.txt`, cut at I-85 (`West edge: I-85`). `uv run areas` turns it into an outline. Both searches (houses and 2-4 unit buildings) only ask OneHome for listings inside it. A listing outside the outline never enters the daily run.
2. **The search.** OneHome has no API, so a headless browser opens the portal with my own saved sign-in, and the one search the portal sends on load is replaced with ours (price caps, beds/baths, outline: `agent/tracks.py`, `agent/rules.py`). The saved searches in my account are not used.
3. **Details and rules.** Each new listing's page gives the MLS record and the county record (taxes, deeds, zoning). Rules drop what I would never buy (over price cap, stale, wrong unit count) and flag what to check (flip, foreclosure, MLS/county mismatch) or like (price cut).
4. **Numbers.** Rent comes from RentCast (a paid API, cached per property, at most 8 new calls per track per day). Tax is price x 40% x the county/city millage; insurance is a % of price. `agent/analysis/underwrite.py` is a port of calculator.net's rental calculator (5% down, 7.21%, 30 years) and gives IRR and the year the property first pays for itself. IRR is compared with the S&P 500's ~10.6%.
5. **What I would pay.** The roommate model works out my monthly cost living in one unit (below), compared with my rent now on base rent only.
6. **Context columns.** Days listed, price cut, the drive home from Ponce City Market at 5 PM on a weekday and the drive to the nearest MARTA station, and police reports within half a mile (Atlanta Police open data).
7. **Output.** `uv run report` writes one page (`data/all.html`): a ranking, a map of all of Atlanta with the zone and pins, and a ledger of what is new or gone. `uv run digest` writes the email.
8. **Every day at 7:30.** A Windows scheduled task runs `scripts/daily_run.ps1`, which refreshes everything, emails me (even on a quiet day: "Houses: 0 new, 17 tracked"), and keeps the two OneHome saved searches in step with the zone. If the sign-in has expired it emails me to run `uv run login`.

**Checking by hand.** Two saved searches in my OneHome account, "Zone - Houses (auto)" and "Zone - Multifamily (auto)", use the same zone and filters as the daily run. `uv run sync-searches` (also run daily) re-saves them whenever the zone or a price rule changes. They are the only ones the tool ever touches.

**Passing on a listing.** `uv run skip "address"` removes it from ranking, map and email.

## Setup (once)

Uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run playwright install chromium
```

## Commands

| Command | What it does |
| --- | --- |
| `uv run login` | Opens a browser so you can log in to OneHome. Press Enter in the terminal when done. Saves the session to `.auth/` (git-ignored). |
| `uv run check` | Checks the saved session still works. Prints `LOGGED IN` or `EXPIRED` (exit code 0 / 1). |
| `uv run listings [--limit N] [--track single\|multi]` | Stage 1. Asks OneHome for the track's search (agent/tracks.py) inside your zone outline; nothing from your saved searches is used. Each listing is tagged with its neighborhood (`*` in the output = inside the outline but not on your list). 100 per request; more takes one extra request per 100 with a pause. Writes `data/listings.jsonl`. |
| `uv run fields [--n N]` | Opens N listing pages (human pace), saves samples to `debug/fields/`, regenerates the OneHome models. |
| `uv run gen-models` | Regenerates the OneHome models from the saved samples. |
| `uv run details [--limit N]` | Stage 2. Skips listings that already fail your rules on search data (price, status, days on market), then opens each remaining listing page at human pace and records the MLS listing + county record (zoning, taxes, sale history). Reuses listings it already has. Writes `data/details.jsonl`. |
| `uv run filter [--max-dom N] [--track multi]` | Stage 3. Applies your rules (`agent/rules.py`). Keeps every listing and logs why it passed or was dropped, plus red flags `!` (flip, foreclosure in the sale history, MLS vs county mismatch) and upsides `+` (price cut). |
| `uv run rules` | Prints every rule with where it came from, its source and how it was checked, then what the real county records show (deed types, land-use codes). |
| `uv run airbnb-comps "address:beds" ...` | Runs AirROI's free Airbnb calculator on the addresses in a visible Chrome window. You tick Cloudflare's "Verify you are human" box; it never clicks that itself. Saves the estimate and its ~50 comps to `data/airbnb_comps.json`. |
| `uv run comps [--months N] [--track multi]` | Sold comps over the same outline (not-on-your-list neighborhoods included, marked `*`): median $/sqft by neighborhood, ZIP and overall (a listing is compared with its neighborhood, then its ZIP, then everything, whichever first has 5+ sales). Pages through the sold feed (about 1 minute; the daily job refreshes it weekly). The search is written out (tracks.py `sold_query`) with the same buy box as the live search, nothing inherited from a saved search. Every sale ever seen is kept in `data/comps_history.jsonl` (OneHome's sold feed only reaches back about ten months, so the history now grows instead of rolling off). Houses are compared on $/sqft; 2-4 unit buildings have no square footage or bedrooms in the sold feed, so they are compared on price per unit (Duplex 2, Triplex 3, Quadruplex 4): a thin comp (7 sales), labelled with its sale count. Writes `data/comps.json`. |
| `uv run rank [--max-rent-calls N] [--track multi]` | Stage 4. Price vs area, rent, tax, insurance, underwriting, ranking and "works at". **RentCast is off by default** (0 new calls; cached estimates are free). Turn it on with `--max-rent-calls N` once everything else is tested. Writes `data/rank.md`. |
| `uv run report` | Everything in one place, one page `data/all.html` (plus `all.md`): an **In your zone** ranking and a **Map** of all of Atlanta with every listing pinned (an **Outside your zone** tab appears only if a manual search outside the outline is added). Columns include price cut, days listed, drive times and crime within half a mile. No top-N. Keeps `data/tracker.json` (first seen, price, last seen; dropped listings stay listed as "no longer listed"). |
| `uv run skip "address" [-r reason] [--undo] [--list]` | Mark a listing "would not buy" (bad condition etc.). It leaves the ranking, map and emails and stays under "Passed on". Stored in `data/excluded.json`. |
| `uv run digest [--mark-sent]` | Builds the email (`data/digest.html`): price cuts, listings never emailed before, and the best five still on the market. Always prints SEND (a quiet day says so). `--mark-sent` records what was emailed. |
| `uv run sync-searches [--dry-run]` | Keeps three saved searches in your OneHome account ("Zone - Houses (auto)", "Zone - Multifamily (auto)", "Zone - West (auto)") in step with the zone and price rules, for checking listings by hand. A search that already matches is left alone; a changed one is saved again and the old copy deleted. Only names ending "(auto)" are touched. |
| `scripts/daily_run.ps1` | The daily job: check login, sync the two saved searches, run every track (`listings`, `details`, `filter`, `rank` with at most 8 new RentCast calls per track), `report`, `digest`, then a headless `claude -p` sends the email through the Gmail connector. The full page (`data/all.html`, table + map, one self-contained file) is attached to the email as `houses-<date>.html`: open it in Chrome. (Headless Claude has no Artifact tool, so the private claude.ai page is refreshed only when asked in an interactive session.) Windows Task Scheduler task `RealEstateAgentDaily`, 7:30 AM (the PC must be on and signed in); `-SkipSearch` reuses today's data, `-NoEmail`, `-Force`. Log in `data/logs/`. `scripts/check_automation.ps1` is a one-off health check (task `RealEstateAgentCheck`, Dec 31 2026) that emails whether the daily runs and emails happened. |
| `uv run areas [--refresh]` | Reads your neighborhood list (`agent/areas.txt`: zone headings and names), matches the names to the City of Atlanta's official neighborhood boundaries and the City of Decatur's (Census), saves them to `agent/data/area.json`, and writes a map to `data/areas_map.html`. Reports any name it could not match. A `West edge: I-85` line in `areas.txt` cuts the area at I-85 (the Downtown Connector, then the leg southwest to the airport): anything west of it is outside. Delete the line to search both sides. |
| `uv run afford --save` | Writes `data/afford_summary.csv`, `afford_by_neighborhood.csv` and `afford_sales.csv`: east and west at $3,000 / $3,500 / $4,000, by neighborhood, with every sale's base cost. |
| `uv run afford [--target N] [--track single|west]` | What is possible in the zone: the most a house can cost for a monthly base cost (mortgage, PMI, tax, insurance, upkeep; no utilities) at or under N (default your apartment's base rent), how many of the houses that actually sold in your neighborhoods came in under it, which neighborhoods, and the chance one sells in a week / month / quarter. Uses `data/comps_history.jsonl`. |
| `uv run report --west` | The separate west-side watch list (SW and NW Atlanta, inside I-285, City of Atlanta, west of I-85/I-75): `data/west_all.html` with a Southwest and a Northwest tab, `west_tracker.json`. Fed by the `west` track (`uv run listings/details/filter/rank --track west`), which the daily run now includes; the digest adds a west-side section and attaches the page as a second file. |
| `uv run sentiment` | Reads your Dislikes and Favorites from OneHome. A house you click Dislike on in the portal or app drops out of the ranking, pages and emails (listed under "Passed on") on the next run; remove the Dislike and it comes back. `uv run skip` does the same by address if you would rather not use OneHome. Stored in git-ignored `data/onehome_dislikes.json`. |
| `uv run oh-estimate [--track T] [--limit N]` | Reads OneHome's own "Estimated Monthly Cost" from each listing page (20% down, about 6.65%, the seller's tax bill, no PMI, no upkeep) and shows it as a column beside ours. Cached in `data/onehome_estimate.json`; only new or re-priced listings are opened. Ours is higher on purpose: 5% down, 7.21%, PMI, full tax, 1% upkeep. |
| `uv run archive [--list]` | Saves a dated, gzipped snapshot of every stage file, the tracker (with each listing's price/status history), comps, crime and route caches and the profile into `data/archive/YYYY-MM-DD/`. Runs daily after the report so nothing is overwritten. Private MLS data: git-ignored. |
| `uv run verify-underwrite` | Runs the underwriting math and the live calculator.net side by side on several scenarios, year by year. Prints PASS / FAIL. |

## Data schema (OneHome)

Every field OneHome returns lives in typed Pydantic models, generated from real samples:

| File | Class | What |
| --- | --- | --- |
| `agent/models/onehome_search_row.py` | `SearchRow` | A listing card in a saved search |
| `agent/models/onehome_listing.py` | `ListingDetail` | Full MLS listing (RESO fields: remarks, units, taxes, features) |
| `agent/models/onehome_public_record.py` | `PublicRecord` | County record via CoreLogic: sale/deed history, tax & assessment history, zoning, flood |

All fields are optional and unknown new fields are allowed, so a new listing never breaks them.
Don't edit them by hand: run `uv run fields --n 5` for more samples.

## Where the numbers come from

Defaults live in `agent/analysis/underwrite.py` (`Assumptions`) and `agent/analysis/costs.py`.
"Secondary" = read via a summary page; confirm on the original before relying on it.

| Number | Value | Source |
| --- | --- | --- |
| Down payment | 5% | Your Feb 10, 2026 pre-approval: $24,500 on $490,000, conventional 4-family primary residence (letter expired ~Apr 2026; it states no rate) |
| Interest rate | 7.21% | Freddie Mac weekly survey, 30-yr fixed, as of Dec 24, 2026 (freddiemac.com/pmms, read directly). Assumes 20% down, so a 5%-down loan can price higher |
| Mortgage insurance | 1.0%/yr of the loan, until the balance is 80% of the price | Fannie Mae: typically 0.58%-1.86% (range 0.2%-2%). Removal at 80% LTV on request, automatic at 78% (Homeowners Protection Act: consumerfinance.gov, fdic.gov). No current insurer rate card was reachable; get a lender quote |
| Closing costs | 3% of price | Georgia buyers pay 2-5% (Redfin), 3-4% (HomeLight) |
| Vacancy | 9.2% | Census Housing Vacancy Survey, Q3 2026 release (Oct 28, 2026): South 9.2%, US 7.6%. Read directly from the release PDF |
| Maintenance | 1% of price/yr | Landlord guides' common baseline (ranges 1-4%). Cross-check from Census 2024 Rental Housing Finance Survey: all operating costs of 2-4 unit properties come to about 2.8% of value; this model's total runs ~3.4% |
| Rent growth | 3.5%/yr | BLS CPI rent of primary residence (CUUR0000SEHA, read from the BLS API), Nov to Nov: 3.47%/yr over 20 years, 3.45% over 30 (last 12 months 3.03%, last 10 years 4.14%). A long-run average |
| Expense growth | 3.0%/yr | Checked piece by piece (details in `underwrite.py`): upkeep follows BLS CPI all items (20 years 2.59%/yr); homestead property tax in Fulton is capped at 3%/yr or inflation (press reports, Georgia HB 581); home insurance has run hotter (NAIC: Georgia average +10.5% 2022 to 2023; LendingTree: +40% 2020 to 2025). Weighted by this model's own cost mix that is about 3.4-3.8%, so 3.0% is on the kind side; try 3.5 for the downside |
| Drive home from Ponce City Market | typical weekday 5 PM | Google Routes API `computeRoutes` (`TRAFFIC_AWARE_OPTIMAL`, future `departureTime`: duration predicted from historical traffic; developers.google.com/maps/documentation/routes). Needs a Google Cloud key with the Routes API enabled in `.env` as `GOOGLE_MAPS_API_KEY` (billing must be enabled on the project; the first 5,000 traffic-aware requests a month are free, and each house is asked once). Without the key the column shows the free-flow OSRM drive and says "(no traffic)". MARTA is always free-flow (OpenStreetMap, OSRM) |
| Crime | reports within 0.5 mi, last 12 months | Atlanta Police Department open data (ArcGIS layer `OpenDataWebsite_Crime_view`, NIBRS incidents with coordinates), read directly. City of Atlanta only; the multiple is against the city's 12-month total scaled to a half-mile circle (134 sq mi city) |
| Appreciation | 3.9%/yr | FHFA house price index, Atlanta metro, through Q3 2026: 3.9% over 40 years (3.8% over 20, 4.3% over 30). Last 10 years 7.5%, last 12 months 1.0% (FHFA data file, read directly). Georgia: 4.4% over 30 years |
| Cost to sell | 8% | calculator.net's own default |
| IRR benchmark | 10.6% | S&P 500 with dividends since 1957 (Damodaran/Shiller data; Fidelity says ~10%). Via summary pages, not confirmed against the original dataset |
| Property tax | price x 40% x mills | 40% is Georgia law. Mills: DeKalb Tax Commissioner 2026 sheet (Atlanta 43.506, Decatur 44.695, unincorporated 44.090, read directly); Atlanta-Fulton 40.940 from the Fulton County Tax Commissioner's own millage table (2024, the latest published; read directly) |
| Insurance | 0.82% of price | Insure.com, May 2025: Atlanta homeowners $2,468 on $300k coverage. Homeowners proxy for a rental policy |
| Multi-unit insurance uplift | x1.25 | Your own rule from the Notion plan. No outside source |

Mortgage insurance is modeled (`pmi_pct`); the calculator.net match is checked with it off, and PMI is checked separately inside `verify-underwrite`.

## Tracks (houses and multifamily share all the code)

Every stage takes `--track single|multi` (default `single`). A track changes only the OneHome search and the file prefix; `details`, `filter`, `rank`, the rules and the underwriting are the same code. Multi files are `data/multi_*.jsonl`, `data/multi_rank.md`, `data/multi_rank.html`. (An older `west` track, SW/NW Atlanta, was a one-off comparison test; it is not part of the daily run.)

| Track | Search | Area |
|---|---|---|
| `single` | single-family houses (OneHome's property-type filter is dropped and `SingleFamilyResidence` is kept locally) | the zone outline |
| `multi` | `MultiFamily`, price cap from your rules | the same zone outline |

```
uv run listings --track multi --limit 800
uv run details  --track multi --limit 300
uv run filter   --track multi
uv run rank     --track multi --max-rent-calls 8
```

Multi differences: the unit count and each unit's beds/baths come from the listing page (`unitType`); rent is one RentCast estimate per unit type (same beds/baths in one building = one call); the listing agent's own stated rents are shown as "listing says $X" for cross-checking only. Price-vs-area is single-family only for now (no multifamily sold comps yet).

## Living in it (the roommate model)

`rank` also answers "what would it cost me each month?" (`agent/analysis/livein.py`). You live in the lowest-rent unit, the other units are rented, and a roommate pays half of what is left.

- **House cost/mo (alone)** = mortgage + mortgage insurance + property tax + home insurance + upkeep, if you paid all of it.
- **You pay/mo (with roommate)** = (house cost minus the other units' rent after 9.2% vacancy) x your 50% share. Vacancy comes off strangers' rent only, not your roommate's.
- **vs whole apartment** = the apartment's base rent minus the house cost; **vs your rent now** = your share of today's rent minus You pay/mo. Positive = the house is cheaper.
- **Base payments only:** `data/profile.json` (private, git-ignored) holds your share now and the whole apartment's base rent from your rent sheet. Utilities, internet and the pet fee are left out on both sides because they follow you either way.
- The IRR column is separate: it values every unit at market rent, so your own unit counts as rent you no longer pay.

## Rules and where they come from

The table lives in `agent/rules.py` (`RULES`); `uv run rules` prints it. Kinds: **drop** removes a listing, **flag** is a warning to check, **signal** is a possible upside.

| Rule | Kind | Setting | Origin | Checked |
|---|---|---|---|---|
| Single-family price | drop | over $500k | your Notion plan | your number |
| 2-4 unit price | drop | over $700k | your Notion plan | your number |
| Units | drop | 2 to 4 only (5+ is a commercial loan) | your Notion plan | reason not independently checked |
| Freshness | drop | over 30 days on market | your Notion plan | your number |
| Status | drop | not Active or Coming Soon | mine (not in Notion) | plain logic |
| Flip | flag | seller bought within 12 months; markup shown, no cutoff | your idea list; 12 months is [ATTOM's flip definition](https://www.attomdata.com/news/market-trends/home-flipping/) | window backed; the listing price stands in for the resale price. The flag also notes FHA's rule (no FHA loan within 90 days of the seller's purchase; second appraisal at 91-180 days if the price is up 100%+, 24 CFR 203.37a), which applies to FHA buyers only |
| Foreclosure | flag | "FORECLOSURE DEED" anywhere in the county sale history | your idea list | works: 8 of 21 records have one (the first version only read the latest deed and found none) |
| MLS vs county units | flag | MLS single/multi vs county "1 FAMILY" text | your idea list | Fulton works; **DeKalb cannot be checked** (its county use is always "RESIDENTIAL-R3") |
| Price cut | signal | lower than previous list price | your idea list (motivated seller) | read from the listing |
| No county record | flag | record missing | mine | plain logic |

DeKalb cross-check: DeKalb's public parcel layer (`dcgis.dekalbcountyga.gov/mapping/rest/services/TaxParcels/MapServer/0`) gives class `R3` for every house (no unit count) and its zoning matched ours. The CoreLogic assessed and market values on DeKalb records are older than DeKalb's current ones, and several owners are LLCs.

## Analysis (pure functions, no browser)

| File | What |
| --- | --- |
| `agent/analysis/underwrite.py` | Port of calculator.net's Rental Property Calculator, with your defaults. Verified against the live calculator. |
| `agent/analysis/costs.py` | Property tax (price x 40% x millage, by city + county), insurance and closing-cost %. Every number is tagged with its source (or marked as your own assumption). |
| `agent/sources/rentcast.py` | RentCast rent estimate. Cached per property, counts calls per month, stops at a ceiling (default 150, set `RENTCAST_MONTHLY_CEILING` in `.env`). Key goes in `.env` as `RENTCAST_API_KEY`. |
| `agent/analysis/analyze.py` | Ranking (highest IRR first; earliest break-even breaks ties) and "what makes it work" (max price / min rent for break-even by year 5 and IRR above 11.3%). |

## Pipeline

Each stage is an independent command. Stages don't import each other; they hand off through
`data/<stage>.jsonl` (one record per line, format in `agent/pipeline.py`). Any stage can be re-run
alone. `data/` and `debug/` are git-ignored: MLS data stays private.

Order: `listings → details → filter → rank → report → digest`

## Ground rules

Default: light and human-paced. Your own logged-in session in a normal browser, minimal page
loads, pauses between pages. The daily job makes one search request per track plus the listing pages it has not seen.

Standing rule (set 2026-12-27): when a public site blocks an automated read, Claude gets around the
block (a real browser, a normal browser identity, human pacing) without asking first. This covers
OneHome, your other personal accounts and public sites. Claude still judges each case: reading public
pages at human volume is fine; anything that would harm a site, hit someone else's account, or scrape
at scale is not, and Claude says so when it declines.
