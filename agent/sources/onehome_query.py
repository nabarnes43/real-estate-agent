"""Shared helper: change the search the OneHome portal runs on load.

The portal always sends one GetListings request when it opens, whatever saved
search you last used. This helper edits that single request on its way out (the
area, the whole search query, the page size) instead of making any additional
request. The saved search is only the shell that triggers the request; the
filters we send come from agent/tracks.py.
"""
from __future__ import annotations

import json


def search_router(*, polygon: list[dict] | None = None, listing_type: list[str] | None = None,
                  size: int | None = None, page_num: int = 0, property_type: str | None = None,
                  any_property_type: bool = False, cities: list[str] | None = None,
                  query: list[dict] | None = None):
    """Return (route_handler, state). state["edited"] becomes True once the request was changed."""
    state = {"edited": False, "url": None, "headers": None, "body": None}

    def handler(route):
        try:
            body = route.request.post_data_json or {}
        except Exception:
            body = {}
        if body.get("operationName") == "GetListings" and not state["edited"]:
            state["edited"] = True
            bp = body["variables"]["browseParameter"]
            if polygon is not None:
                bp["polygon"] = polygon
            if listing_type is not None:
                for q in bp["searchQuery"]:
                    if q.get("type") == "LISTING_TYPE":
                        q["values"] = listing_type
            # Your default saved search is whatever you opened last in the portal, so say what we want.
            if query is not None:
                bp["searchQuery"] = query
            if any_property_type:
                bp["searchQuery"] = [q for q in bp["searchQuery"] if q.get("type") != "PROPERTY_TYPE"]
            elif property_type is not None:
                for q in bp["searchQuery"]:
                    if q.get("type") == "PROPERTY_TYPE":
                        q["values"] = [property_type]
            if cities is not None:   # replace the saved search's own city filters
                for q in bp["searchQuery"]:
                    if q.get("fieldName") in ("property.City", "property.PostalCity"):
                        q["values"] = list(cities)
            if size is not None:
                bp["pageInput"] = {"pageNum": page_num, "size": size}
            state.update(url=route.request.url, headers=dict(route.request.headers), body=body)
            route.continue_(post_data=json.dumps(body))
        else:
            route.continue_()

    return handler, state


_SKIP_HEADERS = {"host", "content-length", "connection", "accept-encoding"}


def more_pages(context, state: dict, wanted: int, page_size: int, pause=(2000, 5000), wait=None,
               enough=None) -> list[dict]:
    """After the first page, fetch pages 1, 2, ... of the same search until `wanted` rows
    (or the end, or until `enough(rows)` says so). One request per page, with a random pause in between, using the same
    session and headers as the portal's own request. `wait(ms)` sleeps between requests."""
    import random

    rows: list[dict] = []
    page_num = 1
    headers = {k: v for k, v in (state["headers"] or {}).items() if k.lower() not in _SKIP_HEADERS}
    while len(rows) < wanted:
        if wait:
            wait(random.uniform(*pause))
        body = json.loads(json.dumps(state["body"]))
        body["variables"]["browseParameter"]["pageInput"] = {"pageNum": page_num, "size": page_size}
        resp = context.request.post(state["url"], headers=headers, data=json.dumps(body))
        try:
            got = resp.json()["data"]["listings"]["listings"] or []
        except Exception:
            break
        rows.extend(got)
        if len(got) < page_size or (enough and enough(rows)):
            break
        page_num += 1
    return rows if enough else rows[:wanted]
