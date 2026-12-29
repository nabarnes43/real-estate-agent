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


def env(name: str) -> str | None:
    """A setting from the environment or the git-ignored .env file (keys never go in code)."""
    import os
    if os.environ.get(name):
        return os.environ[name]
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip()
    return None
