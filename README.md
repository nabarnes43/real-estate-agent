# Real Estate Investing Agent

Local agent that runs my property-picking checklist. See the Notion story for the full pipeline.
Run by hand for now (no scheduler while developing).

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
| `uv run check` | Checks the saved session still works. Prints `LOGGED IN` or `EXPIRED` (exit code 0 / 1). Screenshot in `debug/check.png`. |
| `uv run listings [--limit N]` | Stage 1. Opens your default OneHome saved search (one page) and keeps the first N listings (default 5). Writes `data/listings.jsonl`. |

## Pipeline

Each stage is an independent command. Stages don't import each other; they hand off through
files using one standard record (`Listing` in `agent/pipeline.py`):

```
data/<stage>.jsonl   one Listing per line
```

A stage reads the previous stage's file, adds its fields (in `extra`), and writes its own file.
Any stage can be re-run alone. `data/` is git-ignored: MLS data stays private.

Planned order: `listings → filter → price_vs_area → zoning → rent → underwrite → rank`

## Ground rules

Light and human-paced: your own logged-in session in a normal browser, minimal page loads,
pauses between pages, no stealth tricks. Run manually.
