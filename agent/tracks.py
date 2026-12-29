"""Tracks: the same pipeline run on a different kind of property.

Every stage takes `--track single|multi|west` (default single). A track changes only:
  - which OneHome search the `listings` stage runs (property type, area), and
  - the file prefix, so data/multi_listings.jsonl, data/multi_rank.md, ... never mix with the houses.
Everything else (details, filter, rank, the rules, the underwriting) is shared code.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    name: str
    prefix: str
    kind: str                      # what rules.kind_and_units should see: single_family | multifamily
    onehome_type: str | None       # OneHome PROPERTY_TYPE value; None = drop that filter and filter locally
    subtypes: frozenset | None     # keep only these PropertySubType values (None = any)
    cities: frozenset | None       # keep only these cities (None = use your neighborhood outline)
    region: str | None = None      # "west" = the SW/NW Atlanta area (agent.areas.WestArea) instead of your list


TRACKS = {
    "single": Track("single", "", "single_family", None, frozenset({"SingleFamilyResidence"}), None),
    "multi": Track("multi", "multi_", "multifamily", "MultiFamily", None, None),
    "west": Track("west", "west_", "single_family", None, frozenset({"SingleFamilyResidence"}), None, "west"),
}

def search_query(track: "Track") -> list[dict]:
    """The whole OneHome search, written out here instead of inherited: your default saved search is
    whatever you opened last in the portal, so inheriting it silently changes the results.
    Price caps are your rules (agent/rules.py); beds/baths for houses are copied from your house saved search."""
    from agent import rules
    q = [{"fieldName": "", "type": "LISTING_TYPE", "values": ["FOR_SALE", "COMING_SOON"]},
         {"fieldName": "property.StateOrProvince", "type": "TERMS", "values": ["GA"]}]
    if track.onehome_type:
        q.append({"fieldName": "", "type": "PROPERTY_TYPE", "values": [track.onehome_type]})
    cap = rules.SINGLE_FAMILY_MAX_PRICE if track.kind == "single_family" else rules.MULTIFAMILY_MAX_PRICE
    q.append({"fieldName": "property.ListPrice", "type": "RANGE", "values": ["0", str(cap)]})
    if track.kind == "single_family":
        q += [{"fieldName": "property.BedroomsTotal", "type": "RANGE", "values": ["2", "1000000"]},
              {"fieldName": "property.BathroomsTotalInteger", "type": "RANGE", "values": ["2", "1000000"]}]
    if track.cities:
        q += [{"fieldName": "property.City", "type": "BOOL", "values": sorted(track.cities)},
              {"fieldName": "property.PostalCity", "type": "BOOL", "values": sorted(track.cities)}]
    return q


def sold_query(track: "Track") -> list[dict]:
    """The sold-listings search for price comps: the same buy box as the live search (property type, price cap, beds/baths),
    so a house is compared with houses like the ones it competes with, and nothing is inherited from a saved search."""
    q = [dict(x, values=["SOLD"]) if x["type"] == "LISTING_TYPE" else x for x in search_query(track)]
    q = [x for x in q if x["fieldName"] not in ("property.City", "property.PostalCity")]
    if not any(x["type"] == "PROPERTY_TYPE" for x in q):   # houses: the portal's own "House" type
        q.append({"fieldName": "", "type": "PROPERTY_TYPE", "values": ["House"]})
    return q


_current = TRACKS["single"]


def select(name: str) -> Track:
    global _current
    _current = TRACKS[name]
    return _current


def current() -> Track:
    return _current


def prefix() -> str:
    return _current.prefix


def add_arg(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--track", choices=tuple(TRACKS), default="single",
                    help="single = houses in your neighborhood list (default); multi = 2-4 unit buildings inside the same zone; west = houses in SW and NW Atlanta (inside I-285, west of I-85/I-75)")
