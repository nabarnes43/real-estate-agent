"""Check whether the saved OneHome session still works.

Loads .auth/onehome_state.json in a headless browser, opens OneHome and
reports LOGGED IN or EXPIRED. Saves a screenshot + HTML to debug/ every run.

Exit code: 0 = logged in, 1 = expired / no session (so a scheduler can react).

Usage:
    uv run check
"""
import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from agent.config import (
    DEBUG_DIR,
    LOGGED_IN_MARKER,
    LOGIN_HOSTS,
    ONEHOME_STATE,
    ONEHOME_URL,
)


def check() -> tuple[bool, str]:
    """Return (logged_in, final_url)."""
    DEBUG_DIR.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(ONEHOME_STATE))
        page = context.new_page()
        page.goto(ONEHOME_URL)
        try:
            page.wait_for_load_state("networkidle", timeout=20_000)
        except Exception:
            pass  # some pages never go fully idle; we still have what we need
        url = page.url
        # Positive signal: the logged-in nav. If OneHome changes its layout,
        # this fails loudly instead of reporting a false "logged in".
        has_nav = page.get_by_text(LOGGED_IN_MARKER, exact=True).first.is_visible()
        page.screenshot(path=str(DEBUG_DIR / "check.png"), full_page=True)
        (DEBUG_DIR / "check.html").write_text(page.content())
        browser.close()

    host = urlparse(url).hostname or ""
    bounced = any(host.endswith(h) for h in LOGIN_HOSTS)
    return (has_nav and not bounced), url


def safe_url(url: str) -> str:
    """Drop the query string: OneHome's token encodes email + contact id."""
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}{u.path}"


def main() -> None:
    if not ONEHOME_STATE.exists():
        print("NO SESSION: run `uv run login` first.")
        sys.exit(1)
    logged_in, url = check()
    if logged_in:
        print(f"LOGGED IN  ({safe_url(url)})")
    else:
        print(f"EXPIRED: run `uv run login` again.  ({safe_url(url)})")
    print(f"Snapshot: {DEBUG_DIR / 'check.png'}")
    sys.exit(0 if logged_in else 1)


if __name__ == "__main__":
    main()
