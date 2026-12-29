"""Crime around a listing, from the Atlanta Police Department's own incident data.

[PRIMARY] APD open data, layer OpenDataWebsite_Crime_view (ArcGIS FeatureServer, NIBRS incidents with
latitude/longitude, updated by APD). For each listing we count incidents reported within RADIUS_MI over the last
12 months, split by what the offense was against: person (assault, robbery, homicide ...), property (burglary,
theft, vehicle theft, vandalism ...) and society (drugs, weapons ...).

The city-average circle is the city's 12-month total scaled by circle area / city area (134 sq mi, City of
Atlanta), so "1.4x" means 40% more than a typical half-mile circle anywhere in the city, built-up or not.
It covers the City of Atlanta only (Decatur and unincorporated DeKalb have their own police departments).
Counts are reports, not convictions, and busy commercial streets count high; read them as a rough comparison.
"""
from __future__ import annotations

import json
import math
import time
from datetime import date, timedelta

import urllib.parse
import urllib.request

from agent.config import DATA_DIR

URL = "https://services3.arcgis.com/Et5Qfajgiyosiw4d/ArcGIS/rest/services/OpenDataWebsite_Crime_view/FeatureServer/0/query"
RADIUS_MI = 0.5
CITY_SQ_MI = 134.0
CACHE = DATA_DIR / "crime_cache.json"
CACHE_DAYS = 7


def _query(params: dict) -> dict:
    with urllib.request.urlopen(URL + "?" + urllib.parse.urlencode({**params, "f": "json"}), timeout=60) as r:
        j = json.load(r)
    if "error" in j:
        raise RuntimeError(j["error"])
    return j


def _counts(where: str, point: tuple[float, float] | None = None) -> dict:
    p = {"where": where, "groupByFieldsForStatistics": "Crime_Against",
         "outStatistics": json.dumps([{"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "n"}])}
    if point:
        p.update(geometry=f"{point[1]},{point[0]}", geometryType="esriGeometryPoint", inSR=4326, spatialRel="esriSpatialRelIntersects",
                 distance=RADIUS_MI * 1609.34, units="esriSRUnit_Meter")
    out = {"person": 0, "property": 0, "society": 0}
    for f in _query(p)["features"]:
        a = f["attributes"]
        key = (a.get("Crime_Against") or "").strip().lower()
        if key in out:
            out[key] += a["n"]
    return out


def _since() -> str:
    return f"ReportDate >= timestamp '{(date.today() - timedelta(days=365)).isoformat()} 00:00:00'"


_LIMITS = []


def _limits():
    from agent.areas import CityLimits   # imported late: agent.areas is heavy
    if not _LIMITS:
        _LIMITS.append(CityLimits())
    return _LIMITS[0]


def _load() -> dict:
    if CACHE.exists():
        c = json.loads(CACHE.read_text())
        if time.time() - c.get("saved", 0) < CACHE_DAYS * 86400:
            return c
    return {"saved": time.time(), "city": None, "points": {}}


def for_point(lat: float | None, lon: float | None, cache: dict | None = None) -> dict | None:
    """{person, property, society, person_x, property_x} for the half-mile circle, or None when there is no location."""
    if lat is None or lon is None:
        return None
    from agent.areas import CityLimits
    place = _limits().place(lat, lon)
    if not place or place.get("city") != "Atlanta":   # Decatur and unincorporated DeKalb are policed by someone else
        return None
    own = cache is None
    cache = cache if cache is not None else _load()
    if cache["city"] is None:
        cache["city"] = _counts(_since())
    key = f"{lat:.4f},{lon:.4f}"
    if key not in cache["points"]:
        cache["points"][key] = _counts(_since(), (lat, lon))
    c = cache["points"][key]
    scale = math.pi * RADIUS_MI ** 2 / CITY_SQ_MI
    out = dict(c, radius_mi=RADIUS_MI)
    for k in ("person", "property"):
        avg = cache["city"][k] * scale
        out[k + "_x"] = round(c[k] / avg, 2) if avg else None
    if own:
        CACHE.write_text(json.dumps(cache))
    return out


def save(cache: dict) -> None:
    CACHE.write_text(json.dumps(cache))
