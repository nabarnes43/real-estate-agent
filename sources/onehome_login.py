"""One-time OneHome login.

Opens a normal, visible browser. You log in yourself; the script never sees
your password. When you're done, press Enter in the terminal and the session
(cookies + localStorage) is saved to .auth/onehome_state.json for the daily
reader to reuse.

Usage:
    uv run python -m sources.onehome_login
"""
import os

from playwright.sync_api import sync_playwright

from config import AUTH_DIR, ONEHOME_STATE, ONEHOME_URL


def main() -> None:
    AUTH_DIR.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(ONEHOME_URL)

        input(
            "\nLog in to OneHome in the browser window (open your saved searches "
            "so you can see you're in).\nThen come back here and press Enter to "
            "save the session... "
        )

        context.storage_state(path=str(ONEHOME_STATE))
        os.chmod(ONEHOME_STATE, 0o600)
        print(f"Saved session to {ONEHOME_STATE}")
        print(f"Current page: {page.url}")
        browser.close()


if __name__ == "__main__":
    main()
