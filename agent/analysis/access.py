"""Driving distance from a house to Ponce City Market and to the nearest MARTA rail station.

Routes come from OSRM's public demo server (OpenStreetMap roads, https://router.project-osrm.org): one
"table" request per house gives driving miles and minutes to Ponce City Market and to the three
closest stations by straight line; the nearest of those by driving distance is reported. Results are
cached in data/route_cache.json, so re-runs are free. MARTA stations come from OpenStreetMap
(agent/data/marta_stations.json, downloaded once). OSRM times are free-flow estimates, not rush hour.

Rush hour: with a TomTom key (TOMTOM_API_KEY in .env; free tier, no card) the drive HOME from Ponce City Market is also
asked for a typical weekday 5 PM departure. TomTom's Routing API uses the typical road speeds for that day of week and
time of day when departAt is in the future (docs.tomtom.com, Calculate Route). Cached forever per house.
"""
from __future__ import annotations

import json
import math
import time
import urllib.parse
import urllib.request

from datetime import date, timedelta

from agent.config import DATA_DIR, env

PCM = (33.7726, -84.3656)   # Ponce City Market
OSRM = "https://router.project-osrm.org/table/v1/driving/{coords}?sources=0&destinations={dests}&annotations=distance,duration"
OVERPASS = "https://overpass-api.de/api/interpreter"
from pathlib import Path
STATIONS_FILE = Path(__file__).resolve().parents[1] / "data" / "marta_stations.json"
CACHE_FILE = DATA_DIR / "route_cache.json"
_cache: dict | None = None


def _headers():
    return {"User-Agent": "personal-real-estate-tool/0.1"}


def stations() -> list[dict]:
    if not STATIONS_FILE.exists():
        q = ('[out:json][timeout:90];(node["railway"="station"]["operator"~"MARTA|Metropolitan Atlanta"](33.5,-84.8,34.2,-84.0);'
             'node["railway"="station"]["network"~"MARTA"](33.5,-84.8,34.2,-84.0););out;')
        req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(), headers=_headers())
        with urllib.request.urlopen(req, timeout=120) as r:
            els = json.load(r)["elements"]
        seen, out = set(), []
        for e in els:
            n = e["tags"].get("name", "")
            if n and n not in seen:
                seen.add(n)
                out.append({"name": n, "lat": e["lat"], "lon": e["lon"]})
        STATIONS_FILE.write_text(json.dumps({"source": "OpenStreetMap contributors (Overpass API), ODbL licence", "stations": out}))
    return json.loads(STATIONS_FILE.read_text())["stations"]


def _miles(lat1, lon1, lat2, lon2) -> float:
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat2 - lat1) * 69.0, (lon2 - lon1) * 69.17 * k)


TOMTOM = "https://api.tomtom.com/routing/1/calculateRoute/{o}:{d}/json"
RUSH_HOUR = "17:00:00"


def _rush_day() -> str:
    """A typical weekday at least three days ahead (Wednesday): a future date makes TomTom use typical speeds, not live ones."""
    d = date.today() + timedelta(days=3)
    while d.weekday() != 2:
        d += timedelta(days=1)
    return d.isoformat()


def rush_home(lat: float, lon: float) -> dict | None:
    """Driving home from Ponce City Market at 5 PM on a typical weekday: {"mi", "min", "free_min"}. None without a key or on failure."""
    key = env("TOMTOM_API_KEY")
    if not key:
        return None
    q = urllib.parse.urlencode({"key": key, "departAt": f"{_rush_day()}T{RUSH_HOUR}", "traffic": "true", "travelMode": "car",
                                "routeType": "fastest", "computeTravelTimeFor": "all"})
    url = TOMTOM.format(o=f"{PCM[0]},{PCM[1]}", d=f"{lat},{lon}") + "?" + q
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=_headers()), timeout=60) as r:
            s = json.load(r)["routes"][0]["summary"]
    except Exception as e:
        print(f"TomTom rush-hour lookup failed: {e}")
        return None
    free = s.get("noTrafficTravelTimeInSeconds")
    return {"mi": round(s["lengthInMeters"] / 1609.34, 1), "min": round(s["travelTimeInSeconds"] / 60),
            "free_min": round(free / 60) if free else None}


def for_point(lat: float, lon: float) -> dict | None:
    """{"pcm_mi", "pcm_min", "marta", "marta_mi", "marta_min", "rush"?} or None if the routing service failed."""
    global _cache
    if _cache is None:
        _cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
    key = f"{lat:.4f},{lon:.4f}"
    if key in _cache:
        out = _cache[key]
        if "rush" not in out and (rush := rush_home(lat, lon)):   # a key was added after this house was first looked up
            out["rush"] = rush
            CACHE_FILE.write_text(json.dumps(_cache))
        return out
    near = sorted(stations(), key=lambda s: _miles(lat, lon, s["lat"], s["lon"]))[:3]
    pts = [(lat, lon), PCM] + [(s["lat"], s["lon"]) for s in near]
    coords = ";".join(f"{lo},{la}" for la, lo in pts)
    url = OSRM.format(coords=coords, dests=";".join(str(i) for i in range(1, len(pts))))
    try:
        req = urllib.request.Request(url, headers=_headers())
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.load(r)
        time.sleep(1.0)   # the demo server is shared: stay slow
        dist, dur = d["distances"][0], d["durations"][0]
    except Exception:
        return None
    best = min(range(1, len(dist)), key=lambda i: dist[i] if dist[i] is not None else 1e12)
    out = {"pcm_mi": round(dist[0] / 1609.34, 1), "pcm_min": round(dur[0] / 60),
           "marta": near[best - 1]["name"], "marta_mi": round(dist[best] / 1609.34, 1), "marta_min": round(dur[best] / 60)}
    if rush := rush_home(lat, lon):
        out["rush"] = rush
    _cache[key] = out
    CACHE_FILE.write_text(json.dumps(_cache))
    return out
