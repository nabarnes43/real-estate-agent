"""Keep three saved searches in your OneHome account in step with the zone, for checking listings by hand.

  "Zone - Houses (auto)"        single-family houses inside the zone, under the house price cap
  "Zone - Multifamily (auto)"   2-4 unit buildings inside the same zone, under the multifamily cap
  "Zone - West (auto)"          houses in Southwest and Northwest Atlanta (the west-side watch list), same house price cap;
                                the portal outlines the box the daily job asks for, a little wider than the exact area

They use exactly what the daily job asks OneHome for (agent/tracks.py `search_query`, the outline from
agent/areas.txt), so what you see in the portal is what the pipeline sees. When the zone or a price rule
changes, run `uv run sync-searches`: a search whose outline or filters changed is saved again and the old one
deleted; one that already matches is left alone. Your own saved searches are never touched (only names ending
in "(auto)"). The portal cannot edit a saved search, so "update" means save new, then delete old.

Usage:
    uv run sync-searches            # make the saved searches match the zone
    uv run sync-searches --dry-run  # say what would change
"""
from __future__ import annotations

import argparse
import json

from playwright.sync_api import sync_playwright

from agent import tracks
from agent.areas import WEST_BOX, load_area
from agent.config import ONEHOME_STATE, ONEHOME_URL

API = "https://services.onehome.com/api/savedSearch"
WANTED = {"single": "Zone - Houses (auto)", "multi": "Zone - Multifamily (auto)", "west": "Zone - West (auto)"}
READ_OPS = {"GetListings", "GetPins", "GetSavedSearches", "GetAuthToken", "featureFlags", "GetAlerts",
            "GetMlsLayers", "GetOneHomeUser", "ConsumerSentimentListingIds"}


def wanted_search(name: str, polygon: list[dict]) -> dict:
    """What the saved search for this track should contain."""
    track = tracks.TRACKS[name]
    query = tracks.search_query(track)
    if not any(q.get("type") == "PROPERTY_TYPE" for q in query):   # houses: the portal's own "House" type
        query.append({"fieldName": "", "type": "PROPERTY_TYPE", "values": ["House"]})
    return {"name": WANTED[name], "polygon": polygon, "userQuery": query}


def _norm(search: dict) -> str:
    """Comparable form: the portal adds __typename and may round coordinates."""
    q = sorted(({"f": x.get("fieldName") or "", "t": x["type"], "v": sorted(x["values"])} for x in search["userQuery"]),
               key=lambda x: (x["t"], x["f"]))
    poly = [(round(p["latitude"], 4), round(p["longitude"], 4)) for p in search["polygon"]]
    return json.dumps({"q": q, "p": poly})


def _capture_session(context):
    """Open the portal, start a throwaway save in the UI and stop it before it is sent: that shows the
    user/group ids and the bearer token the portal uses. Also returns the saved searches you already have."""
    page = context.new_page()
    seen: dict = {"existing": None, "post": None}

    def on_response(resp):
        if "graphql" in resp.url:   # the portal asks more than once; the last answer is the complete one
            try:
                seen["existing"] = resp.json()["data"]["savedSearchByGroupId"]
            except Exception:
                return

    def route(r):
        req = r.request
        if req.method == "POST" and req.url.split("?")[0] == API and seen["post"] is None:
            seen["post"] = {"headers": dict(req.headers), "body": req.post_data_json}
            r.abort()
        elif req.method in ("DELETE", "PUT", "PATCH") and req.url.startswith(API):
            r.abort()
        else:
            r.continue_()

    page.on("response", on_response)
    page.route("**/*", route)
    page.goto(ONEHOME_URL)
    page.wait_for_timeout(7000)
    page.locator("button:visible, a:visible").filter(has_text="New Search").first.click()
    page.wait_for_timeout(2500)
    page.locator("button:visible").filter(has_text="Save Search").first.click()
    page.wait_for_timeout(1500)
    page.locator("input:visible").last.fill("probe (not saved)")
    page.locator("button:visible").filter(has_text="Save Search").last.click()
    for _ in range(20):
        if seen["post"]:
            break
        page.wait_for_timeout(500)
    page.close()
    if not seen["post"] or seen["existing"] is None:
        raise SystemExit("Could not read the OneHome session (portal page changed, or the sign-in expired: run `uv run check`).")
    return seen


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="say what would change, change nothing")
    args = ap.parse_args()

    polygon = load_area().onehome_polygon()
    west_polygon = [{"latitude": a, "longitude": b} for a, b in WEST_BOX]
    goal = {name: wanted_search(name, west_polygon if name == "west" else polygon) for name in WANTED}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(ONEHOME_STATE), viewport={"width": 1400, "height": 900})
        seen = _capture_session(context)
        h = seen["post"]["headers"]
        headers = {k: h[k] for k in ("authorization", "content-type", "origin") if k in h}
        ids = {k: seen["post"]["body"][k] for k in ("groupId", "userId")}

        def delete(search: dict) -> None:
            if args.dry_run:
                return
            d = context.request.delete(f"{API}/{search['id']}", headers=headers)
            print("   removed an old copy" if d.ok else f"   could not remove an old copy ({d.status})")

        for name, want in goal.items():
            copies = sorted((s for s in seen["existing"] if s["name"] == want["name"]),
                            key=lambda s: s.get("createdAt") or 0, reverse=True)
            have = copies[0] if copies else None
            if have and _norm(have) == _norm(want):
                print(f"{want['name']}: already matches the zone")
                for extra in copies[1:]:
                    delete(extra)
                continue
            print(f"{want['name']}: {'changed, saving again' if have else 'not there, saving'}")
            if args.dry_run:
                continue
            body = {**ids, "name": want["name"], "polygon": want["polygon"], "setType": "CONSUMER_SAVED_SEARCH",
                    "userQuery": want["userQuery"]}
            r = context.request.post(API, headers=headers, data=json.dumps(body))
            if not r.ok:
                raise SystemExit(f"OneHome refused the save ({r.status}): {r.text()[:200]}")
            for old in copies:   # the new one is saved; now remove what it replaces
                delete(old)
        browser.close()


if __name__ == "__main__":
    main()
