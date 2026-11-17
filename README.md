# Real Estate Investing Agent

Local agent that runs my property-picking checklist. See the Notion story for the full pipeline.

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
