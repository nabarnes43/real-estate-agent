"""OneHome's own "Estimated Monthly Cost" for each listing, read from the listing page, so the ranking can show it next to ours.

OneHome computes it in the page (the data feed has no such field): 20% down, about 6.65%, the seller's last tax bill and its own
insurance guess, no mortgage insurance, no upkeep. Ours uses your terms (5% down, 7.21%, PMI, full tax, 1% upkeep), so ours is higher
on purpose. Both are shown so the gap is visible. Cached in data/onehome_estimate.json by listing id and price; only new or
re-priced listings are fetched (about 8 seconds each, with your saved OneHome login).

    uv run oh-estimate                 # every track
    uv run oh-estimate --track west --limit 20
"""
from __future__ import annotations

import argparse
import json
import re
import time

from agent import tracks
from agent.analysis import rank_report
from agent.config import ONEHOME_STATE as AUTH_STATE
from agent.pipeline import DATA_DIR, read_stage

CACHE = DATA_DIR / "onehome_estimate.json"
TRACK_NAMES = ("single", "multi", "west")


def load() -> dict:
    return json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}


def estimate_for(listing) -> int | None:
    e = load().get(listing.id)
    return e["est"] if e and e.get("price") == listing.price else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--track", choices=TRACK_NAMES + ("all",), default="all")
    ap.add_argument("--limit", type=int, default=60, help="most pages to open this run")
    args = ap.parse_args()
    cache = load()
    todo = []
    for name in (TRACK_NAMES if args.track == "all" else (args.track,)):
        tracks.select(name)
        try:
            todo += [l for l in read_stage("rank") if rank_report.link(l) and (cache.get(l.id) or {}).get("price") != l.price]
        except SystemExit:
            continue
    tracks.select("single")
    todo = todo[:args.limit]
    if not todo:
        print("OneHome estimates are up to date")
        return
    from playwright.sync_api import sync_playwright
    got = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(storage_state=str(AUTH_STATE), viewport={"width": 1300, "height": 900})
        page = ctx.new_page()
        for n, l in enumerate(todo, 1):
            try:
                page.goto(rank_report.link(l), wait_until="domcontentloaded")
                page.wait_for_selector("text=Estimated Monthly Cost", timeout=20000)
                m = re.search(r"Estimated Monthly Cost:\s*\$([\d,]+)", page.inner_text("body"))
                if m:
                    cache[l.id] = {"price": l.price, "est": int(m.group(1).replace(",", "")), "street": l.street}
                    got += 1
                if "_assumptions" not in cache or n == 1:   # what OneHome assumed today (down payment %, rate %)
                    page.get_by_text("VIEW COST BREAKDOWN").first.click()
                    page.wait_for_timeout(1500)
                    vals = page.eval_on_selector_all("input", "els=>els.map(e=>e.value)")
                    pct = [v for v in vals if v.endswith("%")]
                    if len(pct) >= 2:
                        cache["_assumptions"] = {"down": pct[0], "rate": pct[1]}
            except Exception as e:   # one bad page never stops the run
                print(f"  skipped {l.street}: {type(e).__name__}")
            print(f"  [{n}/{len(todo)}] {l.street}: {(cache.get(l.id) or {}).get('est', '-')}")
            if n % 5 == 0:
                CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
            time.sleep(1)
        browser.close()
    CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    print(f"read {got} estimates -> data/onehome_estimate.json")


if __name__ == "__main__":
    main()
