"""Keep everything: a dated, compressed copy of every stage file, every day.

The stage files in data/ are overwritten on each run, so yesterday's search results, listing pages, county records,
rules results and rankings would be lost. `uv run archive` copies them to data/archive/YYYY-MM-DD/ (gzip, about a tenth of
the size), together with the tracker (first seen, price history) and the comps. The daily job runs it after the report.
Nothing here is ever deleted or rewritten except today's own folder. data/ is git-ignored: this is private MLS data.

    uv run archive            # snapshot today
    uv run archive --list     # what has been kept
"""
from __future__ import annotations

import argparse
import gzip
import shutil
from datetime import date

from agent.config import DATA_DIR

ARCHIVE = DATA_DIR / "archive"
PREFIXES = ("", "multi_", "west_")
STAGES = ("listings", "details", "filter", "rank")
EXTRA = ("tracker.json", "comps.json", "multi_comps.json", "west_comps.json", "west_tracker.json", "crime_cache.json", "route_cache.json", "profile.json", "excluded.json")


def snapshot(day: str | None = None) -> tuple[str, int, int]:
    day = day or date.today().isoformat()
    out = ARCHIVE / day
    out.mkdir(parents=True, exist_ok=True)
    files = [DATA_DIR / f"{p}{s}.jsonl" for p in PREFIXES for s in STAGES] + [DATA_DIR / n for n in EXTRA]
    n = size = 0
    for f in files:
        if not f.exists():
            continue
        dst = out / (f.name + ".gz")
        with f.open("rb") as src, gzip.open(dst, "wb", compresslevel=9) as z:
            shutil.copyfileobj(src, z)
        n += 1
        size += dst.stat().st_size
    return day, n, size


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true", help="list the snapshots kept so far")
    args = ap.parse_args()
    if args.list:
        for d in sorted(ARCHIVE.glob("*")) if ARCHIVE.exists() else []:
            files = list(d.glob("*.gz"))
            print(f"{d.name}  {len(files)} files  {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")
        return
    day, n, size = snapshot()
    print(f"archived {n} files for {day} ({size / 1e6:.1f} MB) -> data/archive/{day}/")


if __name__ == "__main__":
    main()
