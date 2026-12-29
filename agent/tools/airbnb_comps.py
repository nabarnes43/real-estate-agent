"""Run AirROI's free Airbnb calculator on a few addresses.

The calculator asks a person to tick Cloudflare's "Verify you are human" box,
so this opens a visible Chrome window, fills in each address, and waits for YOU
to tick the box. It never clicks the check itself.

    uv run airbnb-comps "752 SW Cooper St SW, Atlanta, GA 30315:3" "1154 Sims St SW, Atlanta, GA 30310:4"

Each argument is "address:bedrooms". Results go to data/airbnb_comps.json
(raw estimate + comps) and a short summary prints at the end.
"""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://www.airroi.com/calculator"
OUT = Path("data/airbnb_comps.json")
WAIT_HUMAN_S = 240


def _overlay_open(pg) -> bool:
    return pg.query_selector(".airroi-ts-overlay.airroi-ts-open") is not None


def lookup(pg, address: str, beds: int) -> dict | None:
    got: list[dict] = []

    def on_resp(r):
        if "/calculator/estimate" in r.url and r.status == 200:
            try:
                got.append(r.json())
            except Exception:
                pass

    pg.on("response", on_resp)
    try:
        pg.goto(URL, wait_until="domcontentloaded")
        pg.wait_for_timeout(2500)
        pg.fill("input[name=address]", "")
        pg.type("input[name=address]", address, delay=40)
        pg.wait_for_timeout(2000)
        pg.evaluate(
            "(b)=>{const m=[...document.querySelectorAll('input[name=bedrooms]')]"
            ".find(x=>String(x.value)===String(b)); if(m) m.click()}",
            beds,
        )
        for attempt in range(4):
            pg.click("button:has-text('Estimate yours')", force=True)
            pg.wait_for_timeout(2500)
            if _overlay_open(pg):
                print(f"  -> Tick 'Verify you are human' in the browser window (waiting up to {WAIT_HUMAN_S}s)...")
                try:
                    pg.wait_for_selector(".airroi-ts-overlay.airroi-ts-open", state="detached",
                                         timeout=WAIT_HUMAN_S * 1000)
                except Exception:
                    print("  -> Timed out waiting for the check.")
                    return None
            for _ in range(15):
                if got:
                    break
                pg.wait_for_timeout(1000)
            if got:
                pg.wait_for_timeout(2500)
                return {"estimate": got[-1], "page_text": pg.inner_text("body")}
            print(f"  -> No estimate yet (attempt {attempt + 1}); clicking Estimate again.")
        return None
    finally:
        pg.remove_listener("response", on_resp)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("houses", nargs="+", help='"address:bedrooms", e.g. "1888 Conrad Ave SE, Atlanta, GA 30315:3"')
    args = ap.parse_args()
    results = {}
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=False, channel="chrome")
        except Exception:
            browser = p.chromium.launch(headless=False)
        ctx = browser.new_context(viewport={"width": 1366, "height": 1000}, locale="en-US")
        pg = ctx.new_page()
        for h in args.houses:
            address, _, beds = h.rpartition(":")
            print(f"{address} ({beds} bd)")
            results[address] = lookup(pg, address, int(beds))
        browser.close()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"\nSaved {OUT}")
    for addr, r in results.items():
        if not r:
            print(f"- {addr}: no result")
            continue
        txt = r["page_text"]
        i = txt.find("Median (p50)")
        print(f"- {addr}: {' | '.join(l for l in txt[max(0, i - 400):i + 400].splitlines() if l.strip())[:600]}")
        print(f"  raw estimate keys: {list(r['estimate'])[:15] if isinstance(r['estimate'], dict) else type(r['estimate']).__name__}")


if __name__ == "__main__":
    main()
