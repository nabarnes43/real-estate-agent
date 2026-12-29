"""The search area: a list of neighborhoods grouped into a few easy zones.

You edit `agent/areas.txt` (zone headings and neighborhood names). `uv run areas`
matches each name to the City of Atlanta's official neighborhood boundaries (and
the City of Decatur's from the Census), saves the shapes to agent/data/area.json,
and writes a map you can open (data/areas_map.html).

Every stage that needs the area uses `load_area()`:
  - `area.onehome_polygon()`  one outline that covers every chosen neighborhood
                              (OneHome's search takes a single shape)
  - `area.locate(lat, lon)`   the exact (zone, neighborhood) a point is in, or None
  - `area.tag(lat, lon)`      anything inside the outline: its neighborhood, and whether
                              that neighborhood is on your list (`selected`)
A `West edge: I-85` line in areas.txt cuts the outline at I-85: anything west of it is outside.
Nothing else inside the outline is dropped. Neighborhoods inside it that are not on your list
(the grey ones on the map) are kept and tagged, so you can compare them with your picks.

Boundary sources (public data, personal use):
  City of Atlanta DPCD GIS, Neighborhood layer
  US Census TIGERweb, Incorporated Places (City of Decatur, Avondale Estates) and
  Census Designated Places (the unincorporated DeKalb areas, shown as "(DeKalb)": they are
  Census areas, not official neighborhood names; DeKalb County publishes no neighborhood layer)
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from agent.config import DATA_DIR

HERE = Path(__file__).parent
NAMES_FILE = HERE / "areas.txt"
SHAPES_FILE = HERE / "data" / "neighborhoods.json"   # every Atlanta neighborhood + Decatur
AREA_FILE = HERE / "data" / "area.json"              # just the chosen ones
MAP_FILE = DATA_DIR / "areas_map.html"

ATLANTA = ("https://gis.atlantaga.gov/dpcd/rest/services/AdministrativeArea/"
           "GeopoliticalArea/FeatureServer/1/query")
DECATUR = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
           "Places_CouSub_ConCity_SubMCD/MapServer/4/query")
CENSUS_PLACES = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
                 "Places_CouSub_ConCity_SubMCD/MapServer/{}/query")
COUNTIES = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
            "State_County/MapServer/11/query")
DECATUR_NAME = "City of Decatur"
ATLANTA_REST = "City of Atlanta (no neighborhood assigned)"
DEKALB_REST = "Unincorporated DeKalb County (no named area)"
FULTON_REST = "Fulton County, other (no named area)"

# Spoken or misspelled names -> the official name. Keys are normalized (see norm()).
ALIASES = {
    "summer hill": "Summerhill",
    "peoples town": "Peoplestown",
    "villages at carver": "The Villages at Carver",
    "cheesywood park": "Chosewood Park",
    "bintee park": "Benteen Park",
    "warmwood park": "Ormewood Park",
    "east atlanta village": "East Atlanta",
    "capital gateway": "Capitol Gateway",
    "grand park": "Grant Park",
    "old 4th ward": "Old Fourth Ward",
    "on sea island": "Poncey-Highland",
    "ginnamon park": "Inman Park",
    "reynolds town": "Reynoldstown",
    "robbage town": "Cabbagetown",
    "canler park": "Candler Park",
    "trude hills": "Druid Hills",
    "decatur": DECATUR_NAME,
    "the city of decatur": DECATUR_NAME,
    "virginia highland": "Virginia Highland",
}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# --- geometry (a shape is a list of polygons; a polygon is a list of rings; a ring is [(lat, lon), ...]) ---

def _ring_contains(ring, lat, lon) -> bool:
    inside = False
    n = len(ring)
    for i in range(n):
        (y1, x1), (y2, x2) = ring[i], ring[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def shape_contains(shape, lat: float, lon: float) -> bool:
    # Rings of one polygon: outer ring then holes; toggling on each ring handles holes.
    for polygon in shape:
        if sum(_ring_contains(r, lat, lon) for r in polygon) % 2 == 1:
            return True
    return False


def convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def area_sq_miles(ring) -> float:
    import math
    lat0 = sum(p[0] for p in ring) / len(ring)
    ky, kx = 69.0, 69.17 * math.cos(math.radians(lat0))
    xy = [(lon * kx, lat * ky) for lat, lon in ring]
    a = sum(xy[i][0] * xy[(i + 1) % len(xy)][1] - xy[(i + 1) % len(xy)][0] * xy[i][1] for i in range(len(xy)))
    return abs(a) / 2


def _shape_from_geojson(geom: dict):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return [[[(round(lat, 5), round(lon, 5)) for lon, lat in ring] for ring in poly] for poly in polys]


# --- west edge: the part of the outline on the far side of a highway is cut off ---

def _edge_profile(road: str) -> list[tuple[float, float]]:
    """(lat, lon) points down the middle of a highway, from OpenStreetMap (the map's landmark file).
    Used as a line to stay on one side of. For I-85 that is the Downtown Connector (I-75/85) and the
    leg southwest toward the airport. Carriageways and ramps are collapsed to the median longitude in 0.002 degree bands."""
    from collections import defaultdict
    if not LANDMARKS_FILE.exists():
        raise SystemExit("Highways not downloaded yet. Run `uv run areas --refresh-landmarks`.")
    labels = {"I-85": ("I-85", "I-75/85")}.get(road)
    if labels is None:
        raise SystemExit(f"areas.txt: unknown west edge {road!r} (only I-85 is set up)")
    bands = defaultdict(list)
    for r in json.loads(LANDMARKS_FILE.read_text())["roads"]:
        if r["label"] in labels:
            for lat, lon in r["pts"]:
                bands[round(lat / 0.002)].append((lat, lon))
    med = lambda xs: sorted(xs)[len(xs) // 2]
    return sorted((med([a for a, _ in v]), med([b for _, b in v])) for v in bands.values())


def edge_lon(profile, lat: float) -> float:
    """The highway's longitude at a latitude. Past the ends of the line, the nearest stretch is extended."""
    if lat <= profile[0][0]:
        (la0, lo0), (la1, lo1) = profile[0], profile[min(5, len(profile) - 1)]
    elif lat >= profile[-1][0]:
        (la0, lo0), (la1, lo1) = profile[max(0, len(profile) - 6)], profile[-1]
    else:
        i = next(k for k in range(1, len(profile)) if profile[k][0] >= lat)
        (la0, lo0), (la1, lo1) = profile[i - 1], profile[i]
    return lo0 + (lo1 - lo0) * (lat - la0) / (la1 - la0) if la1 != la0 else lo0


def east_of(profile, lat: float, lon: float) -> bool:
    """True if the point is east of the highway line."""
    return lon > edge_lon(profile, lat)


def read_west_edge() -> str | None:
    for raw in NAMES_FILE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*west edge\s*:\s*(\S+)", raw, re.I)
        if m:
            return m.group(1)
    return None


# --- the area ---

@dataclass
class Area:
    zones: dict[str, dict[str, list]]   # zone -> neighborhood -> shape
    others: dict[str, list] | None = None   # inside the outline but not on your list: neighborhood -> shape
    base: dict[str, list] | None = None     # what is left over: Atlanta with no neighborhood, county land with no named area
    west_edge: str | None = None            # e.g. "I-85": points west of this highway are outside the area

    def tag(self, lat, lon) -> dict | None:
        """None if the point is outside the search outline; otherwise where it is and whether it is on your list."""
        if lat is None or lon is None or not _ring_contains(self.hull(), lat, lon):
            return None
        if self.west_edge:
            if getattr(self, "_edge", None) is None:
                self._edge = _edge_profile(self.west_edge)
            if not east_of(self._edge, lat, lon):
                return None
        hit = self.locate(lat, lon)
        if hit:
            return {"selected": True, "zone": hit[0], "neighborhood": hit[1]}
        for name, shape in (self.others or {}).items():
            if shape_contains(shape, lat, lon):
                return {"selected": False, "zone": None, "neighborhood": name}
        for name, shape in (self.base or {}).items():
            if shape_contains(shape, lat, lon):
                return {"selected": False, "zone": None, "neighborhood": name}
        return {"selected": False, "zone": None, "neighborhood": None}   # inside the outline, in none of the above

    def locate(self, lat, lon) -> tuple[str, str] | None:
        if lat is None or lon is None:
            return None
        for zone, hoods in self.zones.items():
            for name, shape in hoods.items():
                if shape_contains(shape, lat, lon):
                    return zone, name
        return None

    def hull(self) -> list[tuple[float, float]]:
        if getattr(self, "_hull", None):
            return self._hull
        pts = [tuple(p) for hoods in self.zones.values() for shape in hoods.values()
               for poly in shape for ring in poly[:1] for p in ring]
        self._hull = convex_hull(pts)
        return self._hull

    def onehome_polygon(self) -> list[dict]:
        """The one outline OneHome's search request takes, covering every chosen neighborhood."""
        return [{"latitude": lat, "longitude": lon} for lat, lon in self.hull()]


def load_area() -> Area:
    if not AREA_FILE.exists():
        raise SystemExit("No search area built yet. Run `uv run areas` once.")
    d = json.loads(AREA_FILE.read_text())
    conv = lambda shape: [[[tuple(p) for p in ring] for ring in poly] for poly in shape]
    return Area(zones={z: {n: conv(shape) for n, shape in hoods.items()} for z, hoods in d["zones"].items()},
                others={n: conv(shape) for n, shape in d.get("others", {}).items()},
                base={n: conv(shape) for n, shape in d.get("base", {}).items()},
                west_edge=d.get("west_edge"))


# --- building it ---

def _get(url: str, **params) -> dict:
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": "personal-real-estate-tool/0.1"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def download_shapes() -> dict[str, list]:
    shapes: dict[str, list] = {}
    gj = _get(ATLANTA, where="1=1", outFields="NAME", outSR=4326, f="geojson")
    for f in gj["features"]:
        shapes[f["properties"]["NAME"]] = _shape_from_geojson(f["geometry"])
    dec = _get(DECATUR, where="BASENAME='Decatur' AND STATE='13'", outFields="BASENAME", outSR=4326, f="geojson")
    shapes[DECATUR_NAME] = _shape_from_geojson(dec["features"][0]["geometry"])
    # Unincorporated DeKalb and Avondale Estates: Census places, to fill what Atlanta's layer leaves blank.
    box = dict(geometry="-84.50,33.60,-84.10,33.90", geometryType="esriGeometryEnvelope", inSR=4326,
               spatialRel="esriSpatialRelIntersects", outFields="BASENAME", outSR=4326, f="geojson")
    for layer, label in ((5, "{} (DeKalb)"), (4, "{}")):
        gj = _get(CENSUS_PLACES.format(layer), where="STATE='13'", **box)
        for f in gj["features"]:
            base = f["properties"]["BASENAME"]
            if base not in ("Atlanta", "Decatur"):
                shapes[label.format(base)] = _shape_from_geojson(f["geometry"])
    # Leftovers, so no ground inside the outline is unlabeled: Atlanta itself, and the two counties.
    gen = dict(maxAllowableOffset=0.0004, outSR=4326, f="geojson", outFields="BASENAME")
    base = {}
    atl = _get(CENSUS_PLACES.format(4), where="STATE='13' AND BASENAME='Atlanta'", **gen)
    base[ATLANTA_REST] = _shape_from_geojson(atl["features"][0]["geometry"])
    for f in _get(COUNTIES, where="STATE='13' AND COUNTY IN ('089','121')", **gen)["features"]:
        base[DEKALB_REST if f["properties"]["BASENAME"] == "DeKalb" else FULTON_REST] = _shape_from_geojson(f["geometry"])
    SHAPES_FILE.parent.mkdir(exist_ok=True)
    SHAPES_FILE.write_text(json.dumps({
        "source": "City of Atlanta DPCD GIS Neighborhood layer; US Census TIGERweb places and counties",
        "shapes": shapes, "base": base}))
    return shapes


def read_names() -> dict[str, list[str]]:
    zones: dict[str, list[str]] = {}
    zone = None
    for raw in NAMES_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or re.match(r"west edge\s*:", line, re.I):
            continue
        if line.startswith("[") and line.endswith("]"):
            zone = line[1:-1].strip()
            zones.setdefault(zone, [])
        elif zone is None:
            raise SystemExit(f"{NAMES_FILE.name}: a neighborhood before any [Zone] heading: {line}")
        else:
            zones[zone].append(line)
    return zones


def resolve(name: str, shapes: dict[str, list]) -> tuple[str | None, str]:
    """Return (official name or None, how it matched)."""
    by_norm = {norm(k): k for k in shapes}
    n = norm(name)
    if n in by_norm:
        return by_norm[n], "exact"
    if n in ALIASES and ALIASES[n] in shapes:
        return ALIASES[n], f"alias -> {ALIASES[n]}"
    close = difflib.get_close_matches(n, list(by_norm), n=1, cutoff=0.8)
    if close:
        return by_norm[close[0]], f"close match -> {by_norm[close[0]]}"
    return None, "NOT FOUND"


def build(refresh: bool = False) -> Area:
    if refresh or not SHAPES_FILE.exists():
        print("downloading boundaries (City of Atlanta GIS, Census)...")
        shapes = download_shapes()
    else:
        shapes = json.loads(SHAPES_FILE.read_text())["shapes"]

    zones: dict[str, dict[str, list]] = {}
    seen: dict[str, str] = {}
    problems = 0
    for zone, names in read_names().items():
        for name in names:
            official, how = resolve(name, shapes)
            note = "" if how == "exact" else f"   ({how})"
            if official is None:
                problems += 1
                near = difflib.get_close_matches(norm(name), [norm(k) for k in shapes], n=3, cutoff=0.5)
                print(f"  ?? {name:<28}{note}  maybe: {', '.join(near) or 'none'}")
                continue
            if official in seen:
                print(f"  == {name:<28} same as {official} (already in [{seen[official]}]); skipped")
                continue
            seen[official] = zone
            zones.setdefault(zone, {})[official] = shapes[official]
            print(f"  ok {name:<28}-> {official:<26} [{zone}]{note if how != 'exact' else ''}")
    area = Area(zones, west_edge=read_west_edge())
    area.others = unselected_inside(area)
    area.base = json.loads(SHAPES_FILE.read_text()).get("base", {})
    area.base = {n: [[[tuple(p) for p in r] for r in poly] for poly in shape] for n, shape in area.base.items()}
    AREA_FILE.write_text(json.dumps({"zones": zones, "others": area.others, "base": area.base,
                                     "west_edge": area.west_edge}))
    write_map(area)
    return area


# --- reference lines for the map (highways, Moreland Ave, MARTA) from OpenStreetMap ---

LANDMARKS_FILE = HERE / "data" / "landmarks.json"
OVERPASS = "https://overpass-api.de/api/interpreter"
MAP_MARGIN = 0.03   # degrees of map shown around the search outline (enough to show I-285 on the east)
NOT_TRACK = re.compile(r"crossover|yard|lead|tail|pocket|connector", re.I)


def download_landmarks(box: tuple[float, float, float, float]) -> dict:
    """box = (south, west, north, east)."""
    bb = ",".join(f"{v:.4f}" for v in box)
    q = f"""[out:json][timeout:120];(
way["highway"="motorway"]["ref"~"^I (20|75|85|285)"]({bb});
way["highway"~"trunk|primary|secondary"]["name"~"^Moreland Av"]({bb});
way["railway"~"^(subway|light_rail)$"]["operator"~"MARTA|Metropolitan Atlanta"]({bb});
node["railway"="station"]["operator"~"MARTA|Metropolitan Atlanta"]({bb});
);out geom;"""
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": "personal-real-estate-tool/0.1"})
    with urllib.request.urlopen(req, timeout=150) as r:
        data = json.load(r)
    out: dict = {"source": "OpenStreetMap contributors (Overpass API), ODbL licence", "box": list(box),
                 "roads": [], "rail": [], "stations": []}
    for e in data["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node":
            out["stations"].append({"name": t.get("name", ""), "lat": e["lat"], "lon": e["lon"]})
            continue
        pts = [[round(g["lat"], 5), round(g["lon"], 5)] for g in e["geometry"]]
        if t.get("railway"):
            if not NOT_TRACK.search(t.get("name", "")):
                out["rail"].append(pts)
        elif t.get("highway") == "motorway":
            out["roads"].append({"label": t["ref"].replace(" ", "-").replace(";", "/").replace("I-75/I-85", "I-75/85"),
                                 "kind": "highway", "pts": pts})
        else:
            out["roads"].append({"label": "Moreland Ave", "kind": "moreland", "pts": pts})
    LANDMARKS_FILE.write_text(json.dumps(out))
    return out


def load_landmarks(box: tuple[float, float, float, float], refresh: bool = False) -> dict:
    """Highways, Moreland Ave and MARTA for `box`; downloaded again if the saved copy does not cover it."""
    if not refresh and LANDMARKS_FILE.exists():
        d = json.loads(LANDMARKS_FILE.read_text())
        have = d.get("box")
        if have and have[0] <= box[0] and have[1] <= box[1] and have[2] >= box[2] and have[3] >= box[3]:
            return d
    print("downloading highways, Moreland Ave and MARTA lines (OpenStreetMap)...")
    return download_landmarks(box)


# --- the map: one self-contained page (inline SVG, no map tiles, no internet needed) ---

COLORS = [("#2f6fd0", "#6aa3f5"), ("#d4690f", "#f0a05a"), ("#2a9d5c", "#5fd196"), ("#9b4fd0", "#c58df0")]  # light, dark
PLACES = [  # approximate, to help you orient: (name, lat, lon, big)
    ("Ponce City Market", 33.7726, -84.3656, True),
    ("Oakland Cemetery", 33.7479, -84.3725, False), ("Zoo Atlanta", 33.7336, -84.3706, False),
    ("Krog St Market", 33.7547, -84.3641, False), ("East Atlanta Village", 33.7400, -84.3410, False),
    ("Decatur Square", 33.7748, -84.2963, False), ("Lakewood Fairgrounds", 33.7011, -84.3870, False),
]

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="claude:viewport-fit-sides" content="cover">
<title>Search Area Map</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600&family=Space+Grotesk:wght@600&display=swap">
<style>
:root{--bg:#f6f7f9;--panel:#fff;--fg:#1b2330;--muted:#5c6675;--line:#d9dee6;--water:#eef1f5;--hwy:#3c4658;--mor:#a45f06;--rail:#0b7285;--other:#cfd4dc;--other-s:#9aa3b2;--base:#dde2ea;__LIGHT__}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#12161d;--panel:#1a2029;--fg:#e8ecf2;--muted:#9aa5b5;--line:#2c3542;--water:#161b23;--hwy:#b8c3d6;--mor:#e3b04b;--rail:#4fc6dc;--other:#2b3340;--other-s:#566175;--base:#242c39;__DARK__;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#12161d;--panel:#1a2029;--fg:#e8ecf2;--muted:#9aa5b5;--line:#2c3542;--water:#161b23;--hwy:#b8c3d6;--mor:#e3b04b;--rail:#4fc6dc;--other:#2b3340;--other-s:#566175;--base:#242c39;__DARK__;color-scheme:dark}
body{background:var(--bg);color:var(--fg);font:14px/1.5 Inter,system-ui,sans-serif;padding-block:20px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1{font:600 22px 'Space Grotesk',Inter,sans-serif;margin:0 0 4px;text-wrap:balance}
.sub{color:var(--muted);margin:0 0 16px;max-width:70ch}
.wrap{display:grid;grid-template-columns:minmax(0,1fr) 270px;gap:16px;align-items:start}
@media(max-width:820px){.wrap{grid-template-columns:minmax(0,1fr)}}
.map{background:var(--water);border:1px solid var(--line);border-radius:8px;overflow:hidden}
svg{display:block;width:100%;height:auto}
.city{fill:var(--other);stroke:var(--other-s);stroke-width:1}
.olbl{font:400 9px Inter,sans-serif;fill:var(--muted);paint-order:stroke;stroke:var(--water);stroke-width:3px;stroke-linejoin:round;text-anchor:middle;pointer-events:none}
.hood{stroke-width:1.4;fill-opacity:.30;stroke-opacity:.9;transition:fill-opacity .12s}
.hood:hover{fill-opacity:.6}
.lbl{font:600 9.5px Inter,sans-serif;fill:var(--fg);paint-order:stroke;stroke:var(--bg);stroke-width:3px;stroke-linejoin:round;text-anchor:middle;pointer-events:none}
.lm{font:400 9px Inter,sans-serif;fill:var(--muted);paint-order:stroke;stroke:var(--water);stroke-width:3px;pointer-events:none}
.pcm{font:600 11px Inter,sans-serif;fill:var(--fg);paint-order:stroke;stroke:var(--water);stroke-width:3.5px;pointer-events:none}
.st{font:600 8.5px Inter,sans-serif;fill:var(--rail);paint-order:stroke;stroke:var(--water);stroke-width:3px;pointer-events:none}
.road{fill:none;stroke-linecap:round;stroke-linejoin:round}
.hwy{stroke:var(--hwy);stroke-width:3.2;opacity:.85}
.mor{stroke:var(--mor);stroke-width:2.2}
.rail{stroke:var(--rail);stroke-width:2.4;stroke-dasharray:7 3}
.tag{font:700 9px Inter,sans-serif;text-anchor:middle;pointer-events:none}
.pin circle{stroke:var(--bg);stroke-width:2;fill:var(--muted)}.pin text{font:700 10px Inter,sans-serif;fill:#fff;text-anchor:middle;pointer-events:none}
.pin.out circle{stroke:var(--fg);stroke-dasharray:3 2}
.pin.hit circle{fill:#1d7a46}.pin.ok circle{fill:#b07d12}.pin:hover circle{stroke:var(--fg)}
:root{--good:#1d7a46;--warn:#a06f0a}@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--good:#5cc489;--warn:#e2b84f}}:root[data-theme="dark"]{--good:#5cc489;--warn:#e2b84f}
.outline{fill:none;stroke:var(--muted);stroke-width:1.2;stroke-dasharray:6 5}
.side{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.zone{margin:0 0 12px}
.zone h2{font:600 13px Inter,sans-serif;margin:0 0 4px;display:flex;align-items:center;gap:7px}
.sw{width:11px;height:11px;border-radius:3px;background:var(--c)}
.zone p{margin:0;color:var(--muted);font-size:12.5px;line-height:1.55}
.key{border-top:1px solid var(--line);padding-top:8px;margin:0 0 8px;display:grid;gap:4px;font-size:12.5px}
.key span{display:flex;align-items:center;gap:8px}.key svg{width:26px;height:8px;flex:none}
.note{border-top:1px solid var(--line);padding-top:8px;margin:0;color:var(--muted);font-size:12px}
</style></head><body>
<h1>Search area</h1>
<p class="sub">__COUNT__ neighborhoods in __ZONES__ zones. The grey is the City of Atlanta and Decatur; your neighborhoods are drawn in colour on top. Everything inside the dashed outline is searched. Edit <code>agent/areas.txt</code> and run <code>uv run areas</code> to change it.</p>
<div class="wrap">
<div class="map"><svg viewBox="0 0 __W__ __H__" role="img" aria-label="Map of the chosen neighborhoods with highways and MARTA lines">
<defs><clipPath id="clip"><rect x="0" y="0" width="__W__" height="__H__"/></clipPath>
</defs>
<g clip-path="url(#clip)">
__SVG__
</g></svg></div>
<aside class="side">__LEGEND__
<div class="key">
<span><svg viewBox="0 0 26 8"><path d="M0 4H26" class="road hwy"/></svg>I-20, I-75, I-85, I-285</span>
<span><svg viewBox="0 0 26 8"><path d="M0 4H26" class="road mor"/></svg>Moreland Ave</span>
<span><svg viewBox="0 0 26 8"><path d="M0 4H26" class="road rail"/></svg>MARTA rail and stations</span>
</div>
<p class="note">Names marked (DeKalb) are Census areas, not official neighborhoods. North is up. Roads, rail and landmarks are approximate.</p></aside>
</div></body></html>"""


def _centroid(ring):
    a = cx = cy = 0.0
    for i in range(len(ring)):
        (y1, x1), (y2, x2) = ring[i], ring[(i + 1) % len(ring)]
        c = x1 * y2 - x2 * y1
        a += c
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    return (cy / (3 * a), cx / (3 * a)) if a else ring[0]


def unselected_inside(area: Area) -> dict[str, list]:
    """Neighborhoods that sit inside the search outline but are not on your list.
    OneHome returns their listings too (the outline is one shape); they are dropped afterwards."""
    if not SHAPES_FILE.exists():
        return {}
    chosen = {n for hoods in area.zones.values() for n in hoods}
    hull = area.hull()
    out = {}
    for name, shape in json.loads(SHAPES_FILE.read_text())["shapes"].items():
        if name in chosen:
            continue
        ring = max((poly[0] for poly in shape), key=len)
        cla, clo = _centroid(ring)
        # overlaps the outline: a vertex of it is inside, or its middle is, or the outline's middle is inside it
        hcla, hclo = _centroid(hull)
        if (any(_ring_contains(hull, la, lo) for la, lo in ring) or _ring_contains(hull, cla, clo)
                or shape_contains(shape, hcla, hclo)):
            out[name] = [[[tuple(p) for p in r] for r in poly] for poly in shape]
    return dict(sorted(out.items()))


# Places in the neighborhood file that are other cities (Census places), not Atlanta neighborhoods: left off the grey base.
NOT_ATLANTA = {"Avondale Estates", "Brookhaven", "Chamblee", "Clarkston", "College Park", "Doraville", "East Point", "Fairburn",
               "Forest Park", "Hapeville", "Lake City", "Lilburn", "Lithonia", "Mableton", "Marietta", "Pine Lake", "Rockdale",
               "Sandy Springs", "Smyrna", "South Fulton", "Stone Mountain", "Stonecrest", "Tucker", "Union City", "Chattahoochee"}


def write_map(area: Area, refresh_landmarks: bool = False, pins: list[dict] | None = None, out=None, title: str | None = None, fragment: bool = False):
    """The whole City of Atlanta (and Decatur) in grey, your zones in colour on top, then roads, MARTA, labels, pins.

    `pins` = ranked houses: dicts with n (rank), lat, lon, tier (hit|ok|low), tip (hover text), url."""
    import math
    from html import escape

    limits = CityLimits()   # grey ground: both city limits plus every official neighborhood (Atlanta's DeKalb side is in those)
    city = list(limits.cities.values()) + [sh for n, sh in limits.hoods.items() if n not in NOT_ATLANTA]
    ring_pts = [p for shape in city for poly in shape for ring in poly for p in ring] + area.hull()
    pad = 0.012
    lat_lo, lat_hi = min(p[0] for p in ring_pts) - pad, max(p[0] for p in ring_pts) + pad
    lon_lo, lon_hi = min(p[1] for p in ring_pts) - pad, max(p[1] for p in ring_pts) + pad
    land = load_landmarks((lat_lo, lon_lo, lat_hi, lon_hi), refresh_landmarks)
    kx = math.cos(math.radians((lat_lo + lat_hi) / 2))
    W = 1000
    scale = W / ((lon_hi - lon_lo) * kx)
    H = int((lat_hi - lat_lo) * scale)

    def xy(lat, lon):
        return round((lon - lon_lo) * kx * scale, 1), round((lat_hi - lat) * scale, 1)

    def path(shape):
        return "".join("M" + " L".join(f"{x},{y}" for x, y in (xy(la, lo) for la, lo in ring)) + "Z" for poly in shape for ring in poly)

    def line(pts):
        kept, last = [], None
        for la, lo in pts:   # drop vertices closer than 2px to keep the page small
            x, y = xy(la, lo)
            if last is None or abs(x - last[0]) + abs(y - last[1]) >= 2:
                kept.append((x, y)); last = (x, y)
        return "M" + " L".join(f"{x},{y}" for x, y in kept) if len(kept) > 1 else ""

    svg, labels, legend = [], [], []
    for shape in city:
        svg.append(f'<path class="city" fill-rule="evenodd" d="{path(shape)}"/>')

    # your zones in colour, only east of the edge road (I-85) when there is one
    prof = getattr(area, "edge_prof", None) or (_edge_profile(area.west_edge) if area.west_edge else None)
    west_side = getattr(area, "edge_side", "east") == "west"   # the west-side area lies WEST of its edge road; yours lies east of I-85
    if prof:
        edge = [(lat_hi - (lat_hi - lat_lo) * i / 80, 0.0) for i in range(81)]
        edge = [(la, edge_lon(prof, la)) for la, _ in edge]
        far = lon_lo - 0.05 if west_side else lon_hi + 0.05
        east = edge + [(lat_lo, far), (lat_hi, far)]
        svg.append(f'<clipPath id="eastclip"><path d="{path([[east]])}"/></clipPath><g clip-path="url(#eastclip)">')
    cut = []
    for zi, (zone, hoods) in enumerate(area.zones.items()):
        for name, shape in hoods.items():
            svg.append(f'<path class="hood" fill-rule="evenodd" style="fill:var(--z{zi});stroke:var(--z{zi})" d="{path(shape)}">'
                       f'<title>{escape(name)} ({escape(zone)})</title></path>')
            cen = _centroid(max((poly[0] for poly in shape), key=len))
            if prof and east_of(prof, *cen) == west_side:
                cut.append(name)
            else:
                x, y = xy(*cen)
                labels.append(f'<text class="lbl" x="{x}" y="{y}">{escape(name.replace("City of ", ""))}</text>')
        legend.append(f'<div class="zone" style="--c:var(--z{zi})"><h2><span class="sw"></span>{escape(zone)} '
                      f'<span style="color:var(--muted);font-weight:400">({len(hoods)})</span></h2>'
                      f'<p>{", ".join(escape(n) + (" (cut)" if n in cut else "") for n in hoods)}</p></div>')
    if prof:
        svg.append("</g>")
        edge_d = "M" + " L".join(f"{x},{y}" for x, y in (xy(la, lo) for la, lo in edge))
        svg.append(f'<path d="{edge_d}" style="fill:none;stroke:var(--fg);stroke-width:2.6;stroke-dasharray:8 5"/>')
        legend.insert(0, f'<div class="zone"><h2>Edge of the search</h2><p>The dashed black line is {escape(area.west_edge)}: '
                         f'nothing {"east" if west_side else "west"} of it is searched. The dashed grey outline is the shape sent to OneHome.</p></div>')
    hull_d = "M" + " L".join(f"{x},{y}" for x, y in (xy(la, lo) for la, lo in area.hull())) + "Z"
    svg.append(f'<path class="outline" d="{hull_d}"/>')

    for r in land["rail"]:
        d = line(r)
        if d:
            svg.append(f'<path class="road rail" d="{d}"/>')
    for r in land["roads"]:
        d = line(r["pts"])
        if d:
            svg.append(f'<path class="road {"hwy" if r["kind"] == "highway" else "mor"}" d="{d}"/>')

    # a tag for each road, at the visible point farthest from the centre
    for lab in sorted({r["label"] for r in land["roads"]}):
        best = None
        for r in land["roads"]:
            if r["label"] == lab:
                for la, lo in r["pts"]:
                    x, y = xy(la, lo)
                    if 40 < x < W - 40 and 25 < y < H - 25:
                        dist = (x - W / 2) ** 2 + (y - H / 2) ** 2
                        if best is None or dist > best[0]:
                            best = (dist, x, y)
        if best:
            _, x, y = best
            color = "var(--mor)" if lab == "Moreland Ave" else "var(--hwy)"
            w = 8 * len(lab) + 10
            svg.append(f'<rect x="{x - w / 2:.1f}" y="{y - 8:.1f}" width="{w}" height="15" rx="3" fill="var(--panel)" stroke="{color}" stroke-width="1.2"/>'
                       f'<text class="tag" x="{x}" y="{y + 3:.1f}" style="fill:{color}">{escape(lab)}</text>')
    for st in land["stations"]:
        x, y = xy(st["lat"], st["lon"])
        if 5 < x < W - 5 and 5 < y < H - 5:
            svg.append(f'<circle cx="{x}" cy="{y}" r="3.2" fill="var(--panel)" stroke="var(--rail)" stroke-width="1.8"/>'
                       f'<text class="st" x="{x + 6}" y="{y + 3}">{escape(st["name"])}</text>')
    for name, lat, lon, big in PLACES:
        x, y = xy(lat, lon)
        if big:
            svg.append(f'<path d="M{x},{y - 7} l2,5 5,.4 -4,3.4 1.4,5 -4.4,-2.8 -4.4,2.8 1.4,-5 -4,-3.4 5,-.4z" fill="#e0245e" stroke="var(--bg)" stroke-width="1"/>'
                       f'<text class="pcm" x="{x + 9}" y="{y + 4}">{escape(name)}</text>')
        else:
            svg.append(f'<circle cx="{x}" cy="{y}" r="2.6" fill="var(--muted)"/><text class="lm" x="{x + 5}" y="{y + 3}">{escape(name)}</text>')
    svg += labels

    off_map = 0
    for pin in reversed(pins or []):   # best-ranked drawn last, so they sit on top
        x, y = xy(pin["lat"], pin["lon"])
        if not (8 < x < W - 8 and 8 < y < H - 8):
            off_map += 1
            continue
        g = (f'<g class="pin {pin["tier"]}"><title>{escape(pin["tip"])}</title><circle cx="{x}" cy="{y}" r="10"/>'
             f'<text x="{x}" y="{y + 3.5}"{" style=font-size:8px" if len(str(pin["n"])) > 2 else ""}>{pin["n"]}</text></g>')
        svg.append(f'<a href="{escape(pin["url"])}" target="_blank">{g}</a>' if pin.get("url") else g)
    if pins:
        outside = any("out" in str(p.get("tier", "")) for p in pins)
        ring_note = 'A dashed ring and an "o" (o1, o2...) mean outside your zone, ranked separately. ' if outside else ""
        legend.insert(0, '<div class="zone"><h2>Ranked listings</h2><p>Numbers are the rank in the table. ' + ring_note +
                         '<b style="color:var(--good)">Green</b> meets your target now; <b style="color:var(--warn)">amber</b> would at a lower price or higher rent; '
                         '<b style="color:var(--muted)">grey</b> is further off. Hover for price and IRR; click opens the listing (needs your OneHome login).'
                         + (f' {off_map} listing(s) fall outside this map.' if off_map else "") + '</p></div>')
    svg.append(f'<g transform="translate(24,{H - 22})"><path d="M0 0H{scale / 69.17:.1f}" stroke="var(--fg)" stroke-width="2"/>'
               f'<text class="lm" x="0" y="-5">1 mile</text></g>')

    light_vars = ";".join(f"--z{i}:{c[0]}" for i, c in enumerate(COLORS[:len(area.zones)]))
    dark_vars = ";".join(f"--z{i}:{c[1]}" for i, c in enumerate(COLORS[:len(area.zones)]))
    html = (PAGE.replace("__LIGHT__", light_vars).replace("__DARK__", dark_vars)
            .replace("__COUNT__", str(sum(len(h) for h in area.zones.values()))).replace("__ZONES__", str(len(area.zones)))
            .replace("__W__", str(W)).replace("__H__", str(H))
            .replace("__SVG__", "\n".join(svg)).replace("__LEGEND__", "\n".join(legend)))
    if fragment:   # (css, body) for another page: every rule scoped under #mapview so it cannot touch that page
        css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
        body = html[html.index('<div class="wrap">'):html.rindex("</body>")].replace('class="wrap"', 'class="mapwrap"')
        return _scope_css(css), f'<div id="mapview">{body}</div>'
    if title:
        html = html.replace("<title>Search Area Map</title>", f"<title>{escape(title)}</title>").replace("<h1>Search area</h1>", f"<h1>{escape(title)}</h1>")
    out = out or MAP_FILE
    out.parent.mkdir(exist_ok=True)
    out.write_text(html, encoding="utf-8")


def _scope_css(css: str) -> str:
    """Put every rule of the map's stylesheet under #mapview. The theme variable blocks become #mapview variables;
    page-level rules (body, h1, .sub) are dropped, and .wrap is renamed .mapwrap."""
    def blocks(text):
        depth, start, i = 0, 0, 0
        out = []
        while i < len(text):
            if text[i] == "{":
                if depth == 0:
                    sel = text[start:i].strip()
                    body_start = i + 1
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    out.append((sel, text[body_start:i]))
                    start = i + 1
            i += 1
        return out

    def scope(sel: str) -> str | None:
        if sel in ("body", "h1", ".sub"):
            return None
        if sel == ":root":
            return "#mapview"
        if sel.startswith(":root"):
            return sel + " #mapview"
        return ", ".join("#mapview " + part.strip().replace(".wrap", ".mapwrap") for part in sel.split(","))

    out = []
    for sel, body in blocks(css):
        if sel.startswith("@media"):
            inner = "".join(f"{s}{{{b}}}" for s, b in ((scope(s2), b2) for s2, b2 in blocks(body)) if s)
            out.append(f"{sel}{{{inner}}}")
        elif scope(sel):
            out.append(f"{scope(sel)}{{{body}}}")
    return chr(10).join(out)


# Landmark sanity check: (name, lat, lon, expected neighborhood or None for "outside every chosen one")
CHECKS = [
    ("Oakland Cemetery (city layer: Grant Park)", 33.7479, -84.3725, "Grant Park"),
    ("Grant Park (Zoo Atlanta)", 33.7336, -84.3706, "Grant Park"),
    ("Decatur square", 33.7748, -84.2963, "City of Decatur"),
    ("Inman Park Village", 33.7580, -84.3530, "Inman Park"),
    ("Buckhead (Lenox Square)", 33.8466, -84.3620, None),
    ("Marietta square", 33.9526, -84.5499, None),
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="download the neighborhood boundaries again")
    ap.add_argument("--refresh-landmarks", action="store_true", help="download highways, Moreland Ave and MARTA again")
    args = ap.parse_args()
    print(f"reading {NAMES_FILE.name}\n")
    area = build(args.refresh)
    if args.refresh_landmarks:
        write_map(area, refresh_landmarks=True)
    n = sum(len(h) for h in area.zones.values())
    hull = area.hull()
    print(f"\n{n} neighborhoods in {len(area.zones)} zones; search outline {len(hull)} points, "
          f"about {area_sq_miles(hull):.0f} sq mi")
    print("\nlandmark check:")
    for name, lat, lon, want in CHECKS:
        got = area.locate(lat, lon)
        got_name = got[1] if got else None
        print(f"  {'ok ' if got_name == want or (want is None and got is None) else '?? '}"
              f"{name:<28} {'in ' + got_name if got_name else 'outside the chosen neighborhoods'}")
    print(f"\n-> {AREA_FILE.relative_to(HERE.parent)}\n-> map: {MAP_FILE}")


if __name__ == "__main__":
    main()


# --- city limits (the multifamily track covers all of Atlanta and Decatur, not a neighborhood list) ---

class CityLimits:
    """Which city a point is in (City of Atlanta or City of Decatur, by the official limits), and its neighborhood."""

    def __init__(self):
        d = json.loads(SHAPES_FILE.read_text())
        conv = lambda shape: [[[tuple(p) for p in ring] for ring in poly] for poly in shape]
        self.cities = {"Atlanta": conv(d["base"][ATLANTA_REST]), DECATUR_NAME: conv(d["shapes"][DECATUR_NAME])}
        # Atlanta's official neighborhoods only (the file also holds Decatur and Census places).
        self.hoods = {n: conv(s) for n, s in d["shapes"].items()
                      if n != DECATUR_NAME and not n.endswith("(DeKalb)") and n != "Avondale Estates"}

    def place(self, lat, lon) -> dict | None:
        """{"city": "Atlanta" | "Decatur", "neighborhood": name} or None when outside both cities."""
        if lat is None or lon is None:
            return None
        if shape_contains(self.cities[DECATUR_NAME], lat, lon):
            return {"city": "Decatur", "neighborhood": DECATUR_NAME}
        if shape_contains(self.cities["Atlanta"], lat, lon):
            hood = next((n for n, s in self.hoods.items() if shape_contains(s, lat, lon)), None)
            return {"city": "Atlanta", "neighborhood": hood or "Atlanta (no neighborhood assigned)"}
        return None


# --- the west side: SW and NW Atlanta (the `west` track) ---
# Inside the I-285 perimeter, within the City of Atlanta, and west of the line I-85 makes south of the
# Brookwood split (I-85 goes northeast there, I-75 northwest) and I-75 north of it. Split into a
# Northwest and a Southwest zone along I-20. Highways come from OpenStreetMap.

WEST_FILE = HERE / "data" / "west_roads.json"
SPLIT_LAT = 33.795          # where the Downtown Connector splits (Brookwood interchange)
WEST_BOX = [(33.60, -84.60), (33.60, -84.36), (33.93, -84.36), (33.93, -84.60)]   # what OneHome is asked for;
# the real test (perimeter, edge, city limits) is `WestArea.tag`.


def download_west_roads() -> dict:
    bb = "33.55,-84.75,34.0,-84.05"
    q = f'[out:json][timeout:120];way["highway"="motorway"]["ref"~"^I (20|75|85|285)"]({bb});out geom;'
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": "personal-real-estate-tool/0.1"})
    with urllib.request.urlopen(req, timeout=150) as r:
        data = json.load(r)
    out = {"source": "OpenStreetMap contributors (Overpass API), ODbL licence",
           "ways": [{"ref": e["tags"].get("ref", ""), "pts": [[round(g["lat"], 5), round(g["lon"], 5)] for g in e["geometry"]]}
                    for e in data["elements"]]}
    WEST_FILE.write_text(json.dumps(out))
    return out


def _median_profile(points, key, val):
    """Collapse points to one (key, median val) per 0.002-degree band of `key` (0 = lat, 1 = lon)."""
    from collections import defaultdict
    bands = defaultdict(list)
    for p in points:
        bands[round(p[key] / 0.002)].append(p)
    med = lambda xs: sorted(xs)[len(xs) // 2]
    return sorted((med([p[key] for p in v]), med([p[val] for p in v])) for v in bands.values())


class WestArea:
    def __init__(self):
        d = json.loads(WEST_FILE.read_text()) if WEST_FILE.exists() else download_west_roads()
        refs = lambda w: {x.strip() for x in w["ref"].split(";")}
        ways = d["ways"]
        self.hull = convex_hull([tuple(p) for w in ways if "I 285" in refs(w) for p in w["pts"]])
        south = [p for w in ways if "I 85" in refs(w) for p in w["pts"] if p[0] <= SPLIT_LAT]
        north = [p for w in ways if "I 75" in refs(w) for p in w["pts"] if p[0] > SPLIT_LAT]
        self.edge = _median_profile(south + north, 0, 1)            # (lat, lon of I-85 / I-75)
        self.i20 = _median_profile([p for w in ways if "I 20" in refs(w) for p in w["pts"]], 1, 0)   # (lon, lat of I-20)
        self.limits = CityLimits()

    def _i20_lat(self, lon: float) -> float:
        prof = self.i20
        if lon <= prof[0][0]:
            return prof[0][1]
        if lon >= prof[-1][0]:
            return prof[-1][1]
        i = next(k for k in range(1, len(prof)) if prof[k][0] >= lon)
        (lo0, la0), (lo1, la1) = prof[i - 1], prof[i]
        return la0 + (la1 - la0) * (lon - lo0) / (lo1 - lo0) if lo1 != lo0 else la0

    def tag(self, lat, lon) -> dict | None:
        """None unless the point is inside I-285, west of the edge, and in the City of Atlanta."""
        if lat is None or lon is None or not _ring_contains(self.hull, lat, lon):
            return None
        if east_of(self.edge, lat, lon):
            return None
        pl = self.limits.place(lat, lon)
        if not pl or pl["city"] != "Atlanta":
            return None
        zone = "Northwest" if lat > self._i20_lat(lon) else "Southwest"
        return {"selected": True, "zone": zone, "neighborhood": pl["neighborhood"]}


class WestMapArea:
    """The west side (SW and NW Atlanta) in the shape write_map wants: zones -> neighborhoods -> shapes, an outline, and the
    I-85 / I-75 edge it lies WEST of. A neighborhood is drawn if any sampled point of its outline is inside the west area."""
    edge_side = "west"
    west_edge = "I-85 / I-75"

    def __init__(self):
        self.west = WestArea()
        self.edge_prof = self.west.edge
        self.others = self.base = None
        self.zones = {"Northwest": {}, "Southwest": {}}
        for name, shape in self.west.limits.hoods.items():
            if name in NOT_ATLANTA:
                continue
            ring = max((poly[0] for poly in shape), key=len)
            sample = [ring[i] for i in range(0, len(ring), max(1, len(ring) // 12))] + [_centroid(ring)]
            hits = [t for t in (self.west.tag(la, lo) for la, lo in sample) if t]
            if hits:
                zone = max(("Northwest", "Southwest"), key=lambda z: sum(1 for t in hits if t["zone"] == z))
                self.zones[zone][name] = shape

    def hull(self):
        return self.west.hull

    def tag(self, lat, lon):
        return self.west.tag(lat, lon)
