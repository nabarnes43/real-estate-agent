"""RentCast rent estimates (long-term rent AVM).

One call per distinct property. Results are cached forever in
data/rentcast_cache.json, so re-running the pipeline never pays twice for the
same house. Calls are counted per month in data/rentcast_usage.json and stop at
a ceiling so a bug can't run up a bill (your plan: 50 free calls a month, a few
cents each after that). Raise the ceiling with RENTCAST_MONTHLY_CEILING in .env.

The API key lives in .env (git-ignored) as RENTCAST_API_KEY and is never printed.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date

from agent.config import DATA_DIR, ROOT

API_URL = "https://api.rentcast.io/v1/avm/rent/long-term"
DEFAULT_CEILING = 150

CACHE_FILE = DATA_DIR / "rentcast_cache.json"
USAGE_FILE = DATA_DIR / "rentcast_usage.json"


class RentCastError(RuntimeError):
    pass


@dataclass
class RentEstimate:
    rent: float                 # monthly
    low: float
    high: float
    comp_count: int
    median_comp_rent: float | None
    cached: bool = False


def _env(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip()
    return None


def _load(path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _save(path, data: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=1))


def calls_this_month() -> int:
    return _load(USAGE_FILE).get(date.today().strftime("%Y-%m"), 0)


def _ceiling() -> int:
    return int(_env("RENTCAST_MONTHLY_CEILING") or DEFAULT_CEILING)


def _cache_key(address: str, property_type: str, beds, baths, sqft) -> str:
    return "|".join(str(x).strip().lower() for x in (address, property_type, beds, baths, sqft))


def is_cached(address: str, property_type: str = "Single Family", beds=None, baths=None, sqft=None) -> bool:
    return _cache_key(address, property_type, beds, baths, sqft) in _load(CACHE_FILE)


def estimate_rent(
    address: str,
    property_type: str = "Single Family",
    beds: int | None = None,
    baths: float | None = None,
    sqft: float | None = None,
) -> RentEstimate:
    """Monthly rent estimate for one property. `address` = "street, city, state zip"."""
    key = _cache_key(address, property_type, beds, baths, sqft)
    cache = _load(CACHE_FILE)
    if key in cache:
        return RentEstimate(**{**cache[key], "cached": True})

    api_key = _env("RENTCAST_API_KEY")
    if not api_key:
        raise RentCastError("RENTCAST_API_KEY is not set (put it in .env)")
    used = calls_this_month()
    if used >= _ceiling():
        raise RentCastError(
            f"RentCast ceiling reached ({used} calls this month). "
            "Raise RENTCAST_MONTHLY_CEILING in .env to continue."
        )

    params = {"address": address, "propertyType": property_type}
    if beds is not None:
        params["bedrooms"] = beds
    if baths is not None:
        params["bathrooms"] = baths
    if sqft:
        params["squareFootage"] = int(sqft)
    req = urllib.request.Request(
        f"{API_URL}?{urllib.parse.urlencode(params)}",
        headers={"X-Api-Key": api_key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as e:
        raise RentCastError(f"RentCast HTTP {e.code} for {address}: {e.read()[:200]!r}") from None

    usage = _load(USAGE_FILE)
    month = date.today().strftime("%Y-%m")
    usage[month] = usage.get(month, 0) + 1
    _save(USAGE_FILE, usage)

    comp_rents = sorted(c["price"] for c in body.get("comparables", []) if c.get("price"))
    median = comp_rents[len(comp_rents) // 2] if comp_rents else None
    est = RentEstimate(
        rent=body["rent"],
        low=body.get("rentRangeLow", body["rent"]),
        high=body.get("rentRangeHigh", body["rent"]),
        comp_count=len(comp_rents),
        median_comp_rent=median,
    )
    cache[key] = {k: v for k, v in asdict(est).items() if k != "cached"}
    _save(CACHE_FILE, cache)
    return est
