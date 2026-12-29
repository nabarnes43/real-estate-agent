"""Standard hand-off between pipeline stages.

Every stage is an independent command. Stages never import each other; they
only talk through files:

    data/<stage>.jsonl   one JSON Listing per line

A stage reads the previous stage's file with `read_stage()`, adds or changes
fields, and writes its own with `write_stage()`. Any stage can be re-run on
its own as long as its input file exists.

Pipeline order (planned):
    listings -> filter -> price_vs_area -> zoning -> rent -> underwrite -> rank
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone

from agent import tracks
from agent.config import DATA_DIR


@dataclass
class Listing:
    # Identity
    id: str                      # "<mls>:<mls number>", e.g. "FMLS:7772021"
    source: str                  # where it came from, e.g. "onehome"
    mls_number: str
    url: str | None = None

    # Address
    street: str | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = None
    lat: float | None = None
    lon: float | None = None

    # Listing basics
    status: str | None = None             # Active, Pending, ...
    property_type: str | None = None      # ResidentialIncome, Residential, ...
    property_subtype: str | None = None   # Duplex, Triplex, SingleFamilyResidence, ...
    price: float | None = None
    previous_price: float | None = None
    list_date: str | None = None          # YYYY-MM-DD
    days_on_market: int | None = None
    last_change: str | None = None        # NewListing, PriceChange, ...
    last_change_at: str | None = None

    # Size
    beds: int | None = None
    baths: float | None = None
    sqft: float | None = None
    lot_acres: float | None = None

    # Bookkeeping
    fetched_at: str = field(default_factory=lambda: now_iso())
    # Fields later stages add (filter result, zoning, rent, numbers...).
    extra: dict = field(default_factory=dict)
    # Untouched source payload so later stages never need to re-fetch.
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "Listing":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stage_path(stage: str):
    return DATA_DIR / f"{tracks.prefix()}{stage}.jsonl"


def write_stage(stage: str, listings: list[Listing]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    path = stage_path(stage)
    with path.open("w") as f:
        for item in listings:
            f.write(json.dumps(asdict(item)) + "\n")


def read_stage(stage: str) -> list[Listing]:
    path = stage_path(stage)
    if not path.exists():
        raise SystemExit(f"No input for this stage: {path} (run the `{stage}` stage first)")
    with path.open() as f:
        return [Listing.from_dict(json.loads(line)) for line in f if line.strip()]
