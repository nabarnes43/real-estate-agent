"""Driving distance from a house to Ponce City Market and to the nearest MARTA rail station.

Routes come from OSRM's public demo server (OpenStreetMap roads, https://router.project-osrm.org): one
"table" request per house gives driving miles and minutes to Ponce City Market and to the three
closest stations by straight line; the nearest of those by driving distance is reported. Results are
cached in data/route_cache.json, so re-runs are free. MARTA stations come from OpenStreetMap
(agent/data/marta_stations.json, downloaded once). Driving times are free-flow estimates, not rush hour.
"""
from __future__ import annotations

import json
import math
import time
import urllib.parse
import urllib.request

from agent.config import DATA_DIR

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


def for_point(lat: float, lon: float) -> dict | None:
    """{"pcm_mi", "pcm_min", "marta", "marta_mi", "marta_min"} or None if the routing service failed."""
    global _cache
    if _cache is None:
        _cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
    key = f"{lat:.4f},{lon:.4f}"
    if key in _cache:
        return _cache[key]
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
    _cache[key] = out
    CACHE_FILE.write_text(json.dumps(_cache))
    return out
