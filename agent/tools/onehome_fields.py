"""Capture OneHome data samples and regenerate the models.

Opens your default saved search, then opens the first N listing pages one at
a time with a 3-8 s pause. Saves the property data each page loads to
debug/fields/ (git-ignored, private), then runs gen-models so
agent/models/onehome_*.py has every field OneHome returns.

Usage:
    uv run fields            # 3 listings
    uv run fields --n 5      # more samples = better field types
"""
import argparse
import json
import random
import shutil
from collections import defaultdict

from playwright.sync_api import sync_playwright

from agent.config import DEBUG_DIR, ONEHOME_STATE, ONEHOME_URL
from agent.tools import gen_models

FIELDS_DIR = DEBUG_DIR / "fields"
LISTING_PAGE = "https://portal.onehome.com/en-US/property/{id}"

# Only property data is kept (never account/login responses).
KEEP = {"GetListings", "ListingById", "PrdById"}


def capture(n: int) -> dict[str, dict]:
    """{"search": {...}, "<MLS>_<id>": {"ListingById": ..., "PrdById": ...}}"""
    captured: dict[str, dict] = defaultdict(dict)
    current = {"key": "search"}

    def on_response(resp):
        if "graphql" not in resp.url:
            return
        try:
            op = (resp.request.post_data_json or {}).get("operationName")
            if op in KEEP and op not in captured[current["key"]]:
                captured[current["key"]][op] = resp.json()
        except Exception:
            pass

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(ONEHOME_STATE))
        page = context.new_page()
        page.on("response", on_response)
        page.goto(ONEHOME_URL)
        page.locator("text=/MLS #\\d+/").first.wait_for(timeout=30_000)
        page.wait_for_timeout(2000)

        rows = captured["search"]["GetListings"]["data"]["listings"]["listings"][:n]
        for row in rows:
            prop = row["property"]
            print(f"  opening {prop.get('StreetNumber')} {prop.get('StreetName')} ...")
            page.wait_for_timeout(random.uniform(3000, 8000))  # human pace
            current["key"] = f"{prop['OriginatingSystemName']}_{prop['ListingId']}"
            page.goto(LISTING_PAGE.format(id=row["id"]))
            page.wait_for_timeout(7000)  # let the listing page finish loading
        browser.close()
    return captured


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=3, help="listing pages to open (default 3)")
    args = ap.parse_args()

    captured = capture(args.n)
    shutil.rmtree(FIELDS_DIR, ignore_errors=True)
    for key, sources in captured.items():
        d = FIELDS_DIR / key
        d.mkdir(parents=True)
        for src, payload in sources.items():
            (d / f"{src}.json").write_text(json.dumps(payload, indent=1))
    print(f"Saved samples for {len(captured) - 1} listings to debug/fields/\n")
    gen_models.main()


if __name__ == "__main__":
    main()
