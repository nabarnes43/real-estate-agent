"""Everything in one place: every ranked listing from every track on one page (table and map tabs), plus a running ledger.

Reads the rank stage of each track (single, west, multi), merges them (best IRR first), and writes
data/all.html and data/all.md. It also keeps data/tracker.json: when each listing was first seen, its price then and
now, and when it was last seen. A listing that drops out of the search is listed as "no longer listed", not forgotten.
No filtering and no top-N: every listing the rank stage analyzed or could not analyze is on the page.
"""
from __future__ import annotations

import json
from datetime import date

from agent import excluded, tracks
from agent.analysis import rank_report
from agent.pipeline import DATA_DIR, read_stage
from agent.stages.rank_stage import sort_key

LEDGER = DATA_DIR / "tracker.json"
LABELS = {"single": "East side", "west": "West side", "multi": "Multifamily"}
ACTIVE = ("single", "multi")   # the real pipelines. The west side was a one-off test: its files stay on disk but it is not reported


def load_all() -> list[tuple[str, object]]:
    out, passed = [], excluded.load()
    for name in ACTIVE:
        tracks.select(name)
        try:
            out += [(LABELS[name], l) for l in read_stage("rank") if l.id not in passed]
        except SystemExit:
            print(f"skipped {name}: no rank output yet")
    tracks.select("single")
    return out


def for_artifact(src, dst) -> None:
    """A full HTML page -> the fragment the Artifact tool wants (its own title, meta, fonts, style, body; no doc tags)."""
    import re
    t = src.read_text(encoding="utf-8")
    keep = [re.search(r"<title>.*?</title>", t, re.S).group(0), '<meta name="claude:viewport-fit-sides" content="cover">']
    keep += re.findall(r'<link rel="stylesheet"[^>]*>', t) + re.findall(r"<style>.*?</style>", t, re.S)
    body = re.search(r"<body>(.*)</body>", t, re.S).group(1)
    dst.write_text(chr(10).join(keep) + chr(10) + body, encoding="utf-8")


def in_zone(label: str, l, area) -> bool:
    """Both searches only ask OneHome for your zone; this is a safety net for old files from before that."""
    return area.tag(l.lat, l.lon) is not None


def pins_for(rows, labels, prefix: str = "") -> list[dict]:
    """Numbered pins for the map. The number is the row's # in the table (its place in the ranking)."""
    out = []
    for n, (l, label) in enumerate(zip(rows, labels), 1):
        r = l.extra["rank"]
        if r["status"] != "analyzed" or l.lat is None or l.lon is None:
            continue
        tier = "hit" if r["meets_target"] else "ok" if (r["irr"] or 0) > 0.08 else "low"
        irr = f"{r['irr']:.1%}" if r["irr"] is not None else "n/a"
        out.append({"n": f"{prefix}{n}", "lat": l.lat, "lon": l.lon, "tier": tier + (" out" if prefix else ""), "url": rank_report.link(l),
                    "tip": f"#{prefix}{n} {l.street} ({label}), ${l.price:,.0f}, IRR {irr}, rent ${r['rent']:,.0f}/mo, {l.days_on_market} days listed"})
    return out


def main() -> None:
    today = date.today().isoformat()
    ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
    pairs = load_all()
    pairs.sort(key=lambda p: sort_key(p[1]))
    seen = set()
    meta = []
    for label, l in pairs:
        seen.add(l.id)
        e = ledger.setdefault(l.id, {"first_seen": today, "first_price": l.price, "track": label})
        if e.get("price") is not None and e["price"] != l.price:
            e["price_prev"], e["price_changed"] = e["price"], today   # a price change is news worth an email
        e.update(last_seen=today, price=l.price, street=l.street, track=label)
        meta.append({"track": label, "first": e["first_seen"]})
    passed = excluded.load()
    active = {LABELS[t] for t in ACTIVE}
    gone = sorted((dict(e) for k, e in ledger.items() if k not in seen and k not in passed and e.get("track") in active),
                  key=lambda e: e["last_seen"], reverse=True)
    LEDGER.write_text(json.dumps(ledger, indent=1))

    rows = [l for _, l in pairs]
    n_new = sum(1 for m in meta if m["first"] == today)
    notes = [f"{len(rows)} listings tracked as of {today} ({n_new} first seen today); {len(gone)} tracked earlier and no longer listed.",
             "Every track is ranked on the same assumptions (5% down, 7.21%, 30-year hold). Rents are RentCast estimates; verify before offering."]
    if passed:
        notes.append("Passed on (not shown above): " + "; ".join(
            f"{e['street']} (${e['price']:,.0f}{', ' + e['reason'] if e['reason'] else ''})" for e in passed.values()))
    from agent.areas import load_area, write_map
    area = load_area()
    zone = [in_zone(m["track"], l, area) for l, m in zip(rows, meta)]
    ins = [(l, m) for l, m, z in zip(rows, meta, zone) if z]
    outs = [(l, m) for l, m, z in zip(rows, meta, zone) if not z]
    groups = [
        {"id": "zone", "title": "In your zone", "rows": [l for l, _ in ins], "meta": [m for _, m in ins], "prefix": "",
         "blurb": "Houses and 2-4 unit buildings inside your neighborhood outline (east of I-85)."},
    ]
    if outs:   # only appears after a manual search outside the zone; the daily searches stay inside it
        groups.append({"id": "outside", "title": "Outside your zone", "rows": [l for l, _ in outs], "meta": [m for _, m in outs],
                       "prefix": "o", "blurb": "A separate ranking for comparison only: listings from a manual search outside your outline. Numbers start at o1."})
    pins = (pins_for([l for l, _ in ins], [m["track"] for _, m in ins])
            + pins_for([l for l, _ in outs], [m["track"] for _, m in outs], "o"))
    map_block = write_map(area, pins=pins, fragment=True)
    (DATA_DIR / "all.html").write_text(rank_report.html(rows, notes, gone=gone, map_block=map_block, groups=groups), encoding="utf-8")
    notes.append(f"{len(ins)} in your zone" + (f", {len(outs)} outside it." if outs else "."))
    (DATA_DIR / "all.md").write_text(rank_report.markdown(rows, notes), encoding="utf-8")
    for_artifact(DATA_DIR / "all.html", DATA_DIR / "artifact_all.html")   # the shape the Artifact tool publishes
    print(f"{len(rows)} listings ({n_new} new today, {len(gone)} no longer listed) -> data/all.html (table + map), data/all.md, data/tracker.json")
