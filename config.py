"""Shared settings."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Saved browser session (cookies + localStorage). Git-ignored.
AUTH_DIR = ROOT / ".auth"
ONEHOME_STATE = AUTH_DIR / "onehome_state.json"

ONEHOME_URL = "https://portal.onehome.com/"
