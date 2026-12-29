"""Your Dislikes (and Favorites) in OneHome, used to drop houses from the ranking, the pages and the emails.

Click "Dislike" on a listing in the OneHome portal (or the app) and the next run of this stage leaves that house out: it goes
under "Passed on" like `uv run skip`, and is never announced again. Remove the Dislike in OneHome and it comes back. Favorites
are saved too (data/onehome_sentiment.json) so the pages can mark them later.

The portal asks OneHome for the whole list in one `ConsumerSentimentListingIds` GraphQL call on load: `affinity: false` is a
Dislike, `true` is a Favorite. OneHome's listing id there is the MLS's `OriginatingSystemKey` (checked against the Favorites view), which each search row carries.

    uv run sentiment            # read your Dislikes / Favorites and update data/onehome_dislikes.json
"""
from __future__ import annotations

import json
from datetime import date

from playwright.sync_api import sync_playwright

from agent import tracks
from agent.config import ONEHOME_STATE, ONEHOME_URL
from agent.pipeline import DATA_DIR, read_stage

SENTIMENT = DATA_DIR / "onehome_sentiment.json"
DISLIKES = DATA_DIR / "onehome_dislikes.json"
TRACK_NAMES = ("single", "multi", "west")


def fetch() -> dict[str, bool]:
    """{OneHome listing id: True for a Favorite, False for a Dislike}, as the portal sees it right now."""
    got: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(storage_state=str(ONEHOME_STATE), viewport={"width": 1400, "height": 900})
        page = ctx.new_page()

        def on_response(resp):
            if "graphql" not in resp.url:
                return
            try:
                data = resp.json()["data"]["listingSentiments"]
            except Exception:
                return
            got["all"] = {x["listingId"]: bool(x["affinity"]) for x in data["listing"] if x.get("affinity") is not None}

        page.on("response", on_response)
        page.goto(ONEHOME_URL)
        for _ in range(30):
            if "all" in got:
                break
            page.wait_for_timeout(500)
        browser.close()
    if "all" not in got:
        raise SystemExit("Could not read your OneHome Dislikes (portal changed, or the sign-in expired: run `uv run check`).")
    return got["all"]


def set_dislike(listing_ids: list[str], on: bool = True) -> dict[str, bool]:
    """Click Dislike (or take it back) on each listing's OneHome page, the way you would. {listing id: done}."""
    from agent.analysis.rank_report import LISTING_PAGE
    done: dict[str, bool] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(storage_state=str(ONEHOME_STATE), viewport={"width": 1400, "height": 900})
        page = ctx.new_page()
        writes: list = []
        page.on("request", lambda r: writes.append(r) if "/api/favorite" in r.url and r.method in ("POST", "DELETE", "PUT") else None)
        for lid in listing_ids:
            writes.clear()
            page.goto(LISTING_PAGE.format(id=lid))
            try:
                btn = page.locator('button:has-text("Dislike")').first
                btn.wait_for(state="visible", timeout=20000)
                page.wait_for_timeout(1500)
                now = "disliked" in (page.locator("aotf-dislike-button aotf-button").first.get_attribute("class") or "")
                if now != on:
                    btn.click()
                    for _ in range(20):
                        if writes:
                            break
                        page.wait_for_timeout(500)
                    got_it = page.get_by_role("button", name="Got it!")
                    if got_it.count():
                        got_it.first.click()
                    page.wait_for_timeout(800)
                done[lid] = bool(writes) or now == on
            except Exception:
                done[lid] = False
        browser.close()
    return done


def onehome_ids(listing) -> set[str]:
    """The ids OneHome might use for this search row."""
    raw = listing.raw or {}
    out = set()
    for part in (raw.get("property") or {}, raw.get("customProperty") or {}, (raw.get("detail") or {}).get("property") or {}):
        for k in ("OriginatingSystemKey",):
            if part.get(k):
                out.add(str(part[k]))
    return out


def main() -> None:
    sentiment = fetch()
    disliked = {k for k, v in sentiment.items() if v is False}
    favorites = sorted(k for k, v in sentiment.items() if v is True)
    SENTIMENT.write_text(json.dumps({"fetched": date.today().isoformat(), "disliked": sorted(disliked), "favorites": favorites}, indent=1))
    old = json.loads(DISLIKES.read_text()) if DISLIKES.exists() else {}
    new = {k: e for k, e in old.items() if e.get("onehome_id") in disliked}   # a Dislike you removed in OneHome drops out here
    for name in TRACK_NAMES:
        tracks.select(name)
        try:
            rows = read_stage("listings")
        except SystemExit:
            continue
        for l in rows:
            hit = onehome_ids(l) & disliked
            if hit and l.id not in new:
                new[l.id] = {"street": l.street, "price": l.price, "reason": "disliked in OneHome", "date": date.today().isoformat(),
                             "onehome_id": next(iter(hit))}
    tracks.select("single")
    DISLIKES.write_text(json.dumps(new, indent=1))
    print(f"{len(disliked)} disliked and {len(favorites)} favorite listings in OneHome; {len(new)} of the houses we track are left out")


if __name__ == "__main__":
    main()
