"""Driving distance from a house to Ponce City Market and to the nearest MARTA rail station.

Routes come from OSRM's public demo server (OpenStreetMap roads, https://router.project-osrm.org): one
"table" request per house gives driving miles and minutes to Ponce City Market and to the three
closest stations by straight line; the nearest of those by driving distance is reported. Results are
cached in data/route_cache.json, so re-runs are free. MARTA stations come from OpenStreetMap
(agent/data/marta_stations.json, downloaded once). OSRM times are free-flow estimates, not rush hour.

Rush hour: with a Google Maps key (GOOGLE_MAPS_API_KEY in .env, Routes API enabled) the drive HOME from Ponce City
Market is also asked for a typical weekday 5 PM departure (Routes API computeRoutes, TRAFFIC_AWARE_OPTIMAL with a future
departureTime: Google predicts the duration from historical traffic; developers.google.com/maps/documentation/routes).
Cached forever per house.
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


ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"
RUSH_HOUR = 17   # 5 PM, Atlanta time


def _eastern_offset_hours(d: date) -> int:
    """-4 during US daylight time (second Sunday of March to first Sunday of November), else -5."""
    def nth_sunday(year, month, n):
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    return -4 if nth_sunday(d.year, 3, 2) <= d < nth_sunday(d.year, 11, 1) else -5


def _rush_departure() -> str:
    """5 PM Atlanta time on a typical weekday (the first Wednesday at least three days ahead), as a UTC timestamp."""
    d = date.today() + timedelta(days=3)
    while d.weekday() != 2:
        d += timedelta(days=1)
    hour_utc = RUSH_HOUR - _eastern_offset_hours(d)
    return f"{d.isoformat()}T{hour_utc:02d}:00:00Z"


def rush_home(lat: float, lon: float) -> dict | None:
    """Driving home from Ponce City Market at 5 PM on a typical weekday: {"mi", "min", "free_min"}. None without a key or on failure."""
    key = env("GOOGLE_MAPS_API_KEY")
    if not key:
        return None
    pt = lambda la, lo: {"location": {"latLng": {"latitude": la, "longitude": lo}}}
    body = {"origin": pt(*PCM), "destination": pt(lat, lon), "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE_OPTIMAL", "departureTime": _rush_departure()}
    headers = {"Content-Type": "application/json", "X-Goog-Api-Key": key,
               "X-Goog-FieldMask": "routes.duration,routes.staticDuration,routes.distanceMeters"}
    try:
        req = urllib.request.Request(ROUTES, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=60) as r:
            rt = json.load(r)["routes"][0]
    except Exception as e:
        print(f"Google Routes rush-hour lookup failed: {e}")
        return None
    secs = lambda v: float(v.rstrip("s")) if v else None
    free = secs(rt.get("staticDuration"))
    return {"mi": round(rt["distanceMeters"] / 1609.34, 1), "min": round(secs(rt["duration"]) / 60),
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
