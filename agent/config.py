"""Shared settings."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Saved browser session (cookies + localStorage). Git-ignored.
AUTH_DIR = ROOT / ".auth"
ONEHOME_STATE = AUTH_DIR / "onehome_state.json"

ONEHOME_URL = "https://portal.onehome.com/"

# Debug snapshots (screenshots + HTML). Git-ignored.
DEBUG_DIR = ROOT / "debug"

# Hosts that mean "you got bounced to sign-in" (session expired).
LOGIN_HOSTS = ("clientsso.corelogic.com",)
# Text only shown in OneHome's nav when logged in.
LOGGED_IN_MARKER = "My Properties"

# Pipeline stage files (data/<stage>.jsonl). Git-ignored: MLS data stays private.
DATA_DIR = ROOT / "data"
