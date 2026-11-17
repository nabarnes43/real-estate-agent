# Real Estate Investing Agent

Local agent that runs my property-picking checklist. Run by hand for now (no scheduler while developing).

**Notion**
- Story / pipeline plan: https://app.notion.com/p/Real-Estate-Investing-Agent-32b77694506b8040b6d1cdc55225df3b
- Ideas, plans, things learned: https://app.notion.com/p/Agent-Ideas-41b77694506b8016a46fff629067916b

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
| `uv run listings [--limit N]` | Stage 1. Opens your default saved search (one page), keeps the first N listings (default 5). Writes `data/listings.jsonl`. |
| `uv run fields [--n N]` | Opens N listing pages (human pace), saves samples to `debug/fields/`, regenerates the OneHome models. |
| `uv run gen-models` | Regenerates the OneHome models from the saved samples. |

## Data schema (OneHome)

Every field OneHome returns lives in typed Pydantic models, generated from real samples:

| File | Class | What |
| --- | --- | --- |
| `agent/models/onehome_search_row.py` | `SearchRow` | A listing card in a saved search |
| `agent/models/onehome_listing.py` | `ListingDetail` | Full MLS listing (RESO fields: remarks, units, taxes, features) |
| `agent/models/onehome_public_record.py` | `PublicRecord` | County record via CoreLogic: sale/deed history, tax & assessment history, zoning, flood |

All fields are optional and unknown new fields are allowed, so a new listing never breaks them.
Don't edit them by hand: run `uv run fields --n 5` for more samples.

## Pipeline

Each stage is an independent command. Stages don't import each other; they hand off through
`data/<stage>.jsonl` (one record per line, format in `agent/pipeline.py`). Any stage can be re-run
alone. `data/` and `debug/` are git-ignored: MLS data stays private.

Planned order: `listings → details → filter → price_vs_area → zoning → rent → underwrite → rank`

## Ground rules

Light and human-paced: your own logged-in session in a normal browser, minimal page loads,
pauses between pages, no stealth tricks. Run manually.
