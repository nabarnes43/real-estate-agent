# Real Estate Investing Agent

Local agent that runs my property-picking checklist. See the Notion story for the full pipeline.

## Setup

Uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run python -m playwright install chromium
```

## OneHome login (one time, or when the session expires)

```bash
uv run python -m sources.onehome_login
```

Log in in the browser window, then press Enter in the terminal. The session is saved to
`.auth/onehome_state.json` (git-ignored, never commit it).
