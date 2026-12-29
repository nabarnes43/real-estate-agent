"""Mark a listing as "would not buy" (bad condition, bad block, whatever). It drops out of the ranking, the map and the
emails, and stays on record under "Passed on" so it is never announced again.

  uv run skip "528 hill st" -r "needs a new roof and foundation"     mark it (address fragment from the tracker)
  uv run skip --list                                                  what you have passed on
  uv run skip "528 hill st" --undo                                    put it back

Stored in data/excluded.json (private, git-ignored). A price cut does not bring a passed-on listing back.
"""
from __future__ import annotations

import argparse
import json
from datetime import date

from agent.pipeline import DATA_DIR

FILE = DATA_DIR / "excluded.json"
LEDGER = DATA_DIR / "tracker.json"


def load() -> dict:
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
    ex = load()
    if args.list or not args.address:
        for k, e in ex.items():
            print(f"{e['street']:<32} {e['date']}  {e['reason']}")
        print(f"{len(ex)} passed on")
        return
    ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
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
    print("run `uv run report` to refresh the pages")
