"""Mark a listing as "would not buy" (bad condition, bad block, whatever). It drops out of the ranking, the map and the
emails, and stays on record under "Passed on" so it is never announced again.

  uv run skip "528 hill st" -r "needs a new roof and foundation"     mark it (address fragment from the tracker)
  uv run skip --list                                                  what you have passed on
  uv run skip "528 hill st" --undo                                    put it back

`skip` also clicks Dislike on the house in your OneHome account (and `--undo` takes it back), so OneHome and this list stay the same.
The reason is kept in data/excluded.json (private, git-ignored). A Dislike you click yourself in OneHome does the same, picked up by
`uv run sentiment`. A price cut does not bring a passed-on listing back.
"""
from __future__ import annotations

import argparse
import json
from datetime import date

from agent.pipeline import DATA_DIR

FILE = DATA_DIR / "excluded.json"
LEDGER = DATA_DIR / "tracker.json"


DISLIKES = DATA_DIR / "onehome_dislikes.json"   # houses you clicked Dislike on in OneHome (uv run sentiment)


def load() -> dict:
    """Everything left out: houses you passed on with `uv run skip`, plus your OneHome Dislikes."""
    d = json.loads(DISLIKES.read_text()) if DISLIKES.exists() else {}
    d.update(json.loads(FILE.read_text()) if FILE.exists() else {})
    return d


def load_manual() -> dict:
    """Only the houses passed on with `uv run skip` (what `save` writes back)."""
    return json.loads(FILE.read_text()) if FILE.exists() else {}


def save(d: dict) -> None:
    FILE.write_text(json.dumps(d, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("address", nargs="?", help="part of the street address")
    ap.add_argument("-r", "--reason", default="", help="why (shown on the page)")
    ap.add_argument("--undo", action="store_true", help="put the listing back")
    ap.add_argument("--list", action="store_true", help="show what you have passed on")
    args = ap.parse_args()
    ex = load_manual()
    if args.list or not args.address:
        for k, e in load().items():
            print(f"{e['street']:<32} {e['date']}  {e['reason']}")
        print(f"{len(ex)} passed on")
        return
    ledger = {}
    for f in (LEDGER, DATA_DIR / "west_tracker.json"):
        ledger.update(json.loads(f.read_text()) if f.exists() else {})
    want = args.address.lower()
    pool = {k: v for k, v in ledger.items() if want in v["street"].lower()}
    if not pool:
        raise SystemExit(f"no tracked listing matches {args.address!r} (run `uv run report` first, or check the spelling)")
    if len(pool) > 1:
        raise SystemExit("more than one match, be more specific:\n" + "\n".join(f"  {v['street']}  (${v['price']:,.0f})" for v in pool.values()))
    (k, v), = pool.items()
    if args.undo:
        ex.pop(k, None)
        print(f"back on the list: {v['street']}")
    else:
        ex[k] = {"street": v["street"], "price": v["price"], "reason": args.reason, "date": date.today().isoformat()}
        print(f"passed on: {v['street']}")
    save(ex)
    portal = _portal_id(k)
    if portal:
        from agent.sources.onehome_sentiment import set_dislike
        ok = set_dislike([portal], on=not args.undo).get(portal)
        print("OneHome: " + (("Dislike removed" if args.undo else "marked Dislike") if ok else "could not change it (do it by hand in OneHome)"))
    else:
        print("OneHome: could not find this listing's page id (do it by hand in OneHome)")
    print("run `uv run report` (and `uv run report --west`) to refresh the pages")


def _portal_id(our_id: str) -> str:
    """OneHome's page id (aotf~...~FMLS) for one of our listing ids, from the saved search rows."""
    from agent import tracks
    from agent.pipeline import read_stage
    for name in ("single", "multi", "west"):
        tracks.select(name)
        try:
            rows = read_stage("listings")
        except SystemExit:
            continue
        for l in rows:
            if l.id == our_id and (l.raw or {}).get("id"):
                tracks.select("single")
                return l.raw["id"]
    tracks.select("single")
    return ""
