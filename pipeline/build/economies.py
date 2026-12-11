"""Detail for the G20 countries other than the United States.

The world map stays one hex grid. China, Germany, Japan, the United Kingdom,
Argentina, Australia, Brazil, Canada, France, India, Indonesia, Italy, Mexico,
Russia, Saudi Arabia, South Africa, South Korea and Turkey each get their own
cities, yields, lenses and map layers, fetched only while the view is zoomed
into that country. The European Union and the African Union are seats, not
countries on this map, so they are not built. Every figure is a published
statistic. United States files are not read except to copy the yield colours,
and those numbers are not copied.

Gold is World Bank GDP (NY.GDP.MKTP.CD). Food, Production, Science and Culture
are ILO modelled employment in the ISIC sections that match those slots
(A; B+C+F; M+J; R). County FIPS, ACS, BEA, BLS QCEW, FAF5, DoD personnel, the
Religion Census and FEMA have no counterpart here and are left out.

Run: uv run python -m pipeline build economies
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.error
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from pathlib import Path

from ..core.fetch import download, read_manifest
from ..core.geo import MapProjection, Shape, ShapeIndex, geojson_lines, geojson_rings, load_geojson
from ..core.hexgrid import HexGrid
from ..core.paths import RAW, WEB_DATA

REQUIRES: list[str] = []
_PACKS = (
    "chn", "deu", "jpn", "gbr",
    "arg", "aus", "bra", "can", "fra", "ind", "idn", "ita", "mex", "rus", "sau", "zaf", "kor", "tur",
)
PRODUCES = [
    f"countries/{iso}/{name}.json"
    for iso in _PACKS
    for name in (
        "cities", "states", "nation", "lenses", "sources", "resources",
        "infrastructure", "military", "wonders", "trade",
    )
]

SOURCE = "economies"
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
# One World Bank or ILO call for every member is long enough that a publisher
# drops the tail. Each chunk is its own cached file. The figures are merged;
# a missing member is an error, never a copy of another country.
WB_GROUPS = (
    "CHN;DEU;JPN;GBR",
    "ARG;AUS;BRA;CAN;FRA;IND",
    "IDN;ITA;MEX;RUS;SAU;ZAF",
    "KOR;TUR",
)
ILO_GROUPS = (
    "CHN+DEU+JPN+GBR",
    "ARG+AUS+BRA+CAN+FRA+IND",
    "IDN+ITA+MEX+RUS+SAU+ZAF",
    "KOR+TUR",
)
COUNTRIES = (
    "CHN", "DEU", "JPN", "GBR",
    "ARG", "AUS", "BRA", "CAN", "FRA", "IND", "IDN", "ITA", "MEX", "RUS", "SAU", "ZAF", "KOR", "TUR",
)
ISO2 = {
    "CHN": "CN", "DEU": "DE", "JPN": "JP", "GBR": "GB",
    "ARG": "AR", "AUS": "AU", "BRA": "BR", "CAN": "CA", "FRA": "FR", "IND": "IN",
    "IDN": "ID", "ITA": "IT", "MEX": "MX", "RUS": "RU", "SAU": "SA", "ZAF": "ZA",
    "KOR": "KR", "TUR": "TR",
}
# Natural Earth gives the United Kingdom four admin-0 codes. The globe has one.
ADM0 = {
    "CHN": {"CHN"}, "DEU": {"DEU"}, "JPN": {"JPN"}, "GBR": {"GBR", "ENG", "SCT", "WLS", "NIR"},
    "ARG": {"ARG"}, "AUS": {"AUS"}, "BRA": {"BRA"}, "CAN": {"CAN"}, "FRA": {"FRA"}, "IND": {"IND"},
    "IDN": {"IDN"}, "ITA": {"ITA"}, "MEX": {"MEX"}, "RUS": {"RUS"}, "SAU": {"SAU"}, "ZAF": {"ZAF"},
    "KOR": {"KOR"}, "TUR": {"TUR"},
}
BBOX = {
    "CHN": (73.0, 18.0, 135.0, 54.0),
    "DEU": (5.5, 47.0, 15.5, 55.5),
    "JPN": (128.0, 30.0, 146.5, 46.0),
    "GBR": (-8.8, 49.0, 2.0, 61.0),
    "ARG": (-74.0, -56.0, -53.0, -21.0),
    "AUS": (112.0, -44.0, 154.0, -10.0),
    "BRA": (-74.0, -34.0, -34.0, 6.0),
    "CAN": (-141.0, 41.0, -52.0, 84.0),
    "FRA": (-5.5, 41.0, 10.0, 51.5),
    "IND": (68.0, 6.0, 98.0, 36.0),
    "IDN": (95.0, -11.0, 141.0, 6.0),
    "ITA": (6.5, 36.5, 19.0, 47.5),
    "MEX": (-118.0, 14.0, -86.0, 33.0),
    # West of the antimeridian. The whole country is wider than the detail cap;
    # this side still has the published roads and railroads.
    "RUS": (19.0, 41.0, 180.0, 82.0),
    "SAU": (34.0, 16.0, 56.0, 33.0),
    "ZAF": (16.0, -35.0, 33.0, -22.0),
    "KOR": (124.0, 33.0, 131.0, 39.0),
    "TUR": (26.0, 36.0, 45.0, 42.5),
}
LEVEL = {
    "CHN": ("Province", "provinces"),
    "DEU": ("State", "states"),
    "JPN": ("Prefecture", "prefectures"),
    "GBR": ("Country", "countries"),
    "ARG": ("Province", "provinces"),
    "AUS": ("State", "states"),
    "BRA": ("State", "states"),
    "CAN": ("Province", "provinces"),
    "FRA": ("Department", "departments"),
    "IND": ("State", "states"),
    "IDN": ("Province", "provinces"),
    "ITA": ("Province", "provinces"),
    "MEX": ("State", "states"),
    "RUS": ("Region", "regions"),
    "SAU": ("Region", "regions"),
    "ZAF": ("Province", "provinces"),
    "KOR": ("Province", "provinces"),
    "TUR": ("Province", "provinces"),
}
PLACE = {
    "CHN": "China", "DEU": "Germany", "JPN": "Japan", "GBR": "United Kingdom",
    "ARG": "Argentina", "AUS": "Australia", "BRA": "Brazil", "CAN": "Canada",
    "FRA": "France", "IND": "India", "IDN": "Indonesia", "ITA": "Italy",
    "MEX": "Mexico", "RUS": "Russia", "SAU": "Saudi Arabia", "ZAF": "South Africa",
    "KOR": "South Korea", "TUR": "Turkey",
}
CAPITAL = {
    "CHN": (116.4074, 39.9042),
    "DEU": (13.4050, 52.5200),
    "JPN": (139.6917, 35.6895),
    "GBR": (-0.1276, 51.5072),
    "ARG": (-58.3816, -34.6037),
    "AUS": (149.1300, -35.2809),
    "BRA": (-47.8825, -15.7942),
    "CAN": (-75.6972, 45.4215),
    "FRA": (2.3522, 48.8566),
    "IND": (77.2090, 28.6139),
    "IDN": (106.8456, -6.2088),
    "ITA": (12.4964, 41.9028),
    "MEX": (-99.1332, 19.4326),
    "RUS": (37.6173, 55.7558),
    "SAU": (46.6753, 24.7136),
    "ZAF": (28.1881, -25.7461),
    "KOR": (126.9780, 37.5665),
    "TUR": (32.8597, 39.9334),
}
# UN Comtrade reporter codes. India is 699 in the public preview, not ISO 356.
# Partner capitals are only the end of a drawing-aid arc. The export value is
# the published figure; the line is not a route.
REPORTER = {
    "CHN": 156, "DEU": 276, "JPN": 392, "GBR": 826,
    "ARG": 32, "AUS": 36, "BRA": 76, "CAN": 124, "FRA": 251, "IND": 699,
    "IDN": 360, "ITA": 380, "MEX": 484, "RUS": 643, "SAU": 682, "ZAF": 710,
    "KOR": 410, "TUR": 792,
}
PARTNERS = [
    (842, "USA", -77.0369, 38.9072, "United States"),
    (156, "CHN", 116.4074, 39.9042, "China"),
    (276, "DEU", 13.4050, 52.5200, "Germany"),
    (392, "JPN", 139.6917, 35.6895, "Japan"),
    (826, "GBR", -0.1276, 51.5072, "United Kingdom"),
    (251, "FRA", 2.3522, 48.8566, "France"),
    (410, "KOR", 126.9780, 37.5665, "Korea"),
    (528, "NLD", 4.9041, 52.3676, "Netherlands"),
    (380, "ITA", 12.4964, 41.9028, "Italy"),
    (124, "CAN", -75.6972, 45.4215, "Canada"),
    (484, "MEX", -99.1332, 19.4326, "Mexico"),
    (699, "IND", 77.2090, 28.6139, "India"),
    (36, "AUS", 149.1300, -35.2809, "Australia"),
]
COASTAL = {
    ("CHN", "shanghai"): True, ("CHN", "chengdu"): False,
    ("DEU", "hamburg"): True, ("DEU", "munich"): False,
    ("JPN", "tokyo"): True, ("JPN", "nagano"): False,
    ("GBR", "liverpool"): True, ("GBR", "birmingham"): False,
    ("ARG", "plata"): True, ("ARG", "cordoba"): False,
    ("AUS", "melbourne"): True, ("AUS", "canberra"): False,
    ("BRA", "janeiro"): True, ("BRA", "brasilia"): False,
    ("CAN", "halifax"): True, ("CAN", "calgary"): False,
    ("FRA", "nice"): True, ("FRA", "paris"): False,
    ("IND", "chennai"): True, ("IND", "delhi"): False,
    ("IDN", "jakarta"): True, ("IDN", "bandung"): False,
    ("ITA", "naples"): True, ("ITA", "milan"): False,
    ("MEX", "acapulco"): True, ("MEX", "mexico city"): False,
    ("RUS", "krasnodar"): True, ("RUS", "moscow"): False,
    ("SAU", "jeddah"): True, ("SAU", "riyadh"): False,
    ("ZAF", "durban"): True, ("ZAF", "johannesburg"): False,
    ("KOR", "ulsan"): True, ("KOR", "seoul"): False,
    ("TUR", "istanbul"): True, ("TUR", "ankara"): False,
}
REQUIRED = {iso: {name for (i, name) in COASTAL if i == iso} for iso in COUNTRIES}
FUELS = {
    "Coal": ("coal", "Coal", "#4a4a4a"),
    "Gas": ("gas", "Gas", "#e0a050"),
    "Oil": ("oil", "Oil", "#c47b4a"),
    "Petcoke": ("oil", "Oil", "#c47b4a"),
    "Nuclear": ("nuclear", "Nuclear", "#7d6bb5"),
    "Hydro": ("hydro", "Hydro", "#3d8eb9"),
    "Wind": ("wind", "Wind", "#5aa6a0"),
    "Solar": ("solar", "Solar", "#e2c15a"),
    "Biomass": ("biomass", "Biomass", "#6a8f4e"),
    "Waste": ("biomass", "Biomass", "#6a8f4e"),
    "Geothermal": ("geothermal", "Geothermal", "#b85a4a"),
    "Wave and Tidal": ("hydro", "Hydro", "#3d8eb9"),
}
OMITTED = (
    "These United States series have no public counterpart in this build, so they are omitted "
    "rather than copied or filled in: county FIPS and the ACS tables, BEA regional GDP, "
    "BLS QCEW, FAF5 freight, DoD personnel and installation inventories, the U.S. Religion Census, "
    "and FEMA disaster declarations. City industry mixes, household income, rent and home values "
    "are left blank for the same reason."
)


def _get(url: str, rel: str) -> Path:
    return download(SOURCE, url, rel, timeout=600)


def _get_comtrade(url: str, rel: str) -> Path:
    """Comtrade's public preview answers a burst with HTTP 429. Wait, then retry."""
    cached = (RAW / SOURCE / rel).exists()
    if not cached:
        time.sleep(2.5)
    for attempt in range(8):
        try:
            return _get(url, rel)
        except urllib.error.HTTPError as err:
            if err.code != 429 or attempt == 7:
                raise
            time.sleep(8 * (attempt + 1))
    raise SystemExit(f"Comtrade kept refusing {url}")


def _prop(p: dict, *keys: str):
    low = {str(k).lower(): v for k, v in p.items()}
    for k in keys:
        v = p.get(k)
        if v in (None, ""):
            v = low.get(k.lower())
        if v not in (None, ""):
            return v
    return ""


def _norm(name: str) -> str:
    s = name.lower().replace("ü", "u").replace("ö", "o").replace("ä", "a")
    s = s.replace("munich", "munich").replace("munchen", "munich")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _slug(iso: str, name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", _norm(name)).strip("-")
    return f"{iso.lower()}-{s}"


def _num(v):
    try:
        if v in (None, ""):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _load_globe():
    doc = json.loads((WEB_DATA / "globe.json").read_text())
    p = doc["projection"]
    proj = MapProjection(p["min_x"], p["max_y"], p["margin"], kind=p["kind"], lat_s=p["lat_s"], lon0=p["lon0"])
    g = doc["grid"]
    grid = HexGrid(g["radius"], g["cols"], g["rows"])
    abbr = [str(s.get("abbr") or "").upper() for s in doc["states"]]
    return doc, proj, grid, abbr


def _on_land(proj, grid, doc, abbrs, lon, lat, iso: str) -> int:
    x, y = proj.project(lon, lat)
    cell = grid.cell_at(x, y)
    if cell < 0 or doc["water"][cell]:
        return -1
    idx = doc["owner"][cell]
    if idx < 0 or abbrs[idx] != iso:
        return -1
    return cell


def _wb(indicator: str) -> dict:
    out = {}
    for i, group in enumerate(WB_GROUPS):
        url = (
            "https://api.worldbank.org/v2/country/"
            f"{group}/indicator/{indicator}?format=json&mrv=6&per_page=80"
        )
        path = _get(url, f"worldbank/{indicator}_{i}.json")
        doc = json.loads(path.read_text())
        if not isinstance(doc, list) or len(doc) < 2 or not isinstance(doc[1], list):
            raise SystemExit(f"World Bank {indicator} chunk {group} did not return a data page")
        meta = doc[0] if isinstance(doc[0], dict) else {}
        if int(meta.get("pages") or 1) != 1:
            raise SystemExit(f"World Bank {indicator} chunk {group} was truncated; split the request")
        for row in doc[1]:
            iso = row.get("countryiso3code")
            val = row.get("value")
            if iso not in COUNTRIES or val is None:
                continue
            year = int(row["date"])
            prev = out.get(iso)
            if prev is None or year > prev[0]:
                out[iso] = (year, float(val))
    missing = [iso for iso in COUNTRIES if iso not in out]
    if missing:
        raise SystemExit(f"World Bank {indicator} has no value for {', '.join(missing)}")
    return out


def _ilo() -> dict[tuple[str, str], float]:
    out = {}
    for i, group in enumerate(ILO_GROUPS):
        url = (
            "https://rplumber.ilo.org/data/indicator?id=EMP_2EMP_SEX_ECO_NB_A"
            f"&ref_area={group}&sex=SEX_T&timefrom=2024&timeto=2024&format=.csv"
        )
        path = _get(url, f"ilo/EMP_2EMP_SEX_ECO_NB_A_2024_{i}.csv")
        rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
        if not rows:
            raise SystemExit(f"ILO returned no 2024 employment rows for {group.replace('+', ', ')}")
        for row in rows:
            if row.get("sex") != "SEX_T" or row.get("time") != "2024":
                continue
            val = _num(row.get("obs_value"))
            if val is None:
                continue
            out[(row["ref_area"], row["classif1"])] = val
    return out


def _workers(table, iso: str, *codes: str) -> int:
    total = 0.0
    for code in codes:
        val = table.get((iso, code))
        if val is None:
            raise SystemExit(f"ILO has no 2024 {code} for {iso}")
        total += val
    return int(round(total * 1000))


def _regions(doc, proj, grid, abbrs):
    # The 50m admin-1 extract only covers nine large countries (China is in it;
    # Germany, Japan and the United Kingdom are not). The 10m extract has all four.
    path = _get(f"{NE}/ne_10m_admin_1_states_provinces.geojson", "natural_earth/ne_10m_admin_1_states_provinces.geojson")
    features = load_geojson(path)
    by_iso: dict[str, list[dict]] = {iso: [] for iso in COUNTRIES}
    for f in features:
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            continue
        code = str(_prop(p, "adm0_a3", "ADM0_A3", "iso_a3")).upper()
        iso = next((i for i, ok in ADM0.items() if code in ok), None)
        if not iso:
            continue
        rings = geojson_rings(geom)
        if not rings:
            continue
        name = str(_prop(p, "name_en", "NAME_EN", "name", "NAME") or "").strip()
        if not name or name.lower() in {"water", "sea"}:
            continue
        # Natural Earth's UK admin-1 rows are local authorities. Their geonunit
        # is the country (England, Scotland, Wales, Northern Ireland), which is
        # the first-level region the map should open.
        if iso == "GBR":
            unit = str(_prop(p, "geonunit", "GEONUNIT") or "").strip()
            if unit in {"England", "Scotland", "Wales", "Northern Ireland"}:
                name = unit
        iso3166 = str(_prop(p, "iso_3166_2", "ISO_3166_2") or "")
        abbr = iso3166.split("-")[-1].strip().upper() if iso3166 else ""
        if iso == "GBR" and name in {"England", "Scotland", "Wales", "Northern Ireland"}:
            abbr = {"England": "ENG", "Scotland": "SCT", "Wales": "WLS", "Northern Ireland": "NIR"}[name]
            prev = next((row for row in by_iso[iso] if row["name"] == name), None)
            if prev:
                prev["shape"].rings.extend(rings)
                xs = [pt[0] for ring in prev["shape"].rings for pt in ring]
                ys = [pt[1] for ring in prev["shape"].rings for pt in ring]
                prev["shape"].bbox = (min(xs), min(ys), max(xs), max(ys))
                continue
        by_iso[iso].append({"name": name, "abbr": abbr, "shape": Shape(rings)})
    out = {}
    for iso in COUNTRIES:
        rows = by_iso[iso]
        if not rows:
            raise SystemExit(f"Natural Earth admin-1 has no regions for {iso}")
        used = set()
        for i, row in enumerate(rows):
            abbr = row["abbr"] or re.sub(r"[^A-Z]", "", row["name"].upper())[:3] or f"R{i}"
            base = abbr
            n = 2
            while abbr in used:
                abbr = f"{base}{n}"
                n += 1
            used.add(abbr)
            row["abbr"] = abbr
        shapes = [r["shape"] for r in rows]
        index = ShapeIndex(shapes, cell_km=2.0)
        cells = [[] for _ in rows]
        owned = []
        for cell, idx in enumerate(doc["owner"]):
            if doc["water"][cell] or idx < 0 or abbrs[idx] != iso:
                continue
            owned.append(cell)
            col, rowi = grid.col_row(cell)
            lon, lat = proj.inverse(*grid.center(col, rowi))
            hit = index.locate(lon, lat)
            if hit >= 0:
                cells[hit].append(cell)
        region_of = [-1] * grid.size
        q = deque()
        for s, group in enumerate(cells):
            for cell in group:
                region_of[cell] = s
                q.append(cell)
        while q:
            cell = q.popleft()
            s = region_of[cell]
            for j in grid.neighbours(cell):
                if region_of[j] >= 0 or doc["water"][j]:
                    continue
                idx = doc["owner"][j]
                if idx < 0 or abbrs[idx] != iso:
                    continue
                region_of[j] = s
                cells[s].append(j)
                q.append(j)
        level, plural = LEVEL[iso]
        if iso == "GBR":
            names = {r["name"] for r in rows}
            if not ({"England", "Scotland", "Wales"} & names):
                level, plural = "Region", "regions"
        built = []
        for row, group in zip(rows, cells):
            if not group:
                continue
            built.append({
                "name": row["name"], "abbr": row["abbr"], "fips": row["abbr"],
                "level": level, "levelPlural": plural, "cells": group,
                "population": None, "yields": None,
            })
        if not built:
            raise SystemExit(f"{iso} regions did not claim any land hexes")
        out[iso] = built
        print(f"    {iso}: {len(built)} {plural}, {sum(len(r['cells']) for r in built)} hexes")
    return out


def _region_at(regions, proj, grid, lon, lat) -> str:
    x, y = proj.project(lon, lat)
    cell = grid.cell_at(x, y)
    if cell < 0:
        return ""
    for row in regions:
        if cell in set(row["cells"][:1]) or cell in row["_set"]:
            return row["abbr"]
    return ""


def _cities(regions, proj, grid, doc, abbrs):
    path = _get(f"{NE}/ne_10m_populated_places.geojson", "natural_earth/ne_10m_populated_places.geojson")
    features = load_geojson(path)
    found = {iso: {} for iso in COUNTRIES}
    for f in features:
        p = f.get("properties") or {}
        code = str(_prop(p, "ADM0_A3", "adm0_a3", "ISO_A3", "SOV_A3")).upper()
        iso = next((i for i, ok in ADM0.items() if code in ok), None)
        if not iso:
            continue
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        if _on_land(proj, grid, doc, abbrs, lon, lat, iso) < 0:
            # Keep it anyway if a nearby hex is this country; the page snaps.
            pass
        name = str(_prop(p, "NAMEASCII", "NAME_EN", "NAME", "name") or "").strip()
        key = _norm(name).split(" ")[0] if False else _norm(name)
        # "munich" already normalised from munchen
        key = key.replace("munchen", "munich")
        pop = _num(_prop(p, "POP_MAX", "pop_max")) or _num(_prop(p, "POP_MIN", "pop_min")) or 0
        cap = "admin-0 capital" in str(_prop(p, "FEATURECLA", "featurecla")).lower()
        rec = found[iso].get(key)
        if rec is None or pop > rec["population"]:
            found[iso][key] = {
                "name": "Munich" if key == "munich" else name,
                "key": key, "lon": lon, "lat": lat, "population": int(pop), "capital": cap,
            }
    out = {}
    for iso in COUNTRIES:
        rows = list(found[iso].values())
        have = {r["key"] if r["key"] in REQUIRED[iso] else _norm(r["name"]).replace("munchen", "munich") for r in rows}
        # keys are already normalised full names; required names are single words
        have_words = set()
        for r in rows:
            have_words.add(r["key"])
            have_words.update(r["key"].split())
        missing = [n for n in REQUIRED[iso] if n not in have_words and n not in {r["key"] for r in rows}]
        if missing:
            raise SystemExit(f"{iso} is missing populated places: {', '.join(missing)}")
        kept = []
        for r in rows:
            words = set(r["key"].split())
            required = bool(words & REQUIRED[iso]) or r["key"] in REQUIRED[iso]
            if not required and r["population"] < 200_000:
                continue
            kept.append(r)
        kept.sort(key=lambda r: r["population"], reverse=True)
        if len(kept) > 60:
            must = [r for r in kept if set(r["key"].split()) & REQUIRED[iso] or r["key"] in REQUIRED[iso]]
            rest = [r for r in kept if r not in must][: max(0, 60 - len(must))]
            kept = must + rest
            kept.sort(key=lambda r: r["population"], reverse=True)
        for row in regions[iso]:
            row["_set"] = set(row["cells"])
        cities = []
        seen = set()
        for r in kept:
            ident = _slug(iso, r["name"])
            if ident in seen:
                continue
            seen.add(ident)
            words = set(r["key"].split())
            flag = None
            for word in words | {r["key"]}:
                if (iso, word) in COASTAL:
                    flag = COASTAL[(iso, word)]
                    break
            abbr = _region_at(regions[iso], proj, grid, r["lon"], r["lat"])
            city = {
                "id": ident,
                "name": r["name"],
                "full": f"{r['name']}, {PLACE[iso]}",
                "states": [abbr] if abbr else [],
                "lon": round(r["lon"], 4),
                "lat": round(r["lat"], 4),
                "population": r["population"] or None,
                "capital": r["capital"],
                "employed": None,
                "yields": None,
            }
            if flag is not None:
                city["coastal"] = flag
            cities.append(city)
        for row in regions[iso]:
            row.pop("_set", None)
        print(f"    {iso}: {len(cities)} cities")
        out[iso] = cities
    return out


def _lines(kind: str, proj, grid, doc, abbrs, cls_of, cap: int):
    url = f"{NE}/ne_10m_{kind}.geojson"
    path = _get(url, f"natural_earth/ne_10m_{kind}.geojson")
    features = load_geojson(path)
    bags = {iso: [] for iso in COUNTRIES}
    for f in features:
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            continue
        cls = cls_of(str(_prop(p, "type", "TYPE", "featurecla") or ""))
        if cls is None:
            continue
        for line in geojson_lines(geom):
            if len(line) < 2:
                continue
            xs = [pt[0] for pt in line]
            ys = [pt[1] for pt in line]
            for iso, box in BBOX.items():
                if max(xs) < box[0] or min(xs) > box[2] or max(ys) < box[1] or min(ys) > box[3]:
                    continue
                step = max(1, len(line) // 12)
                sample = line[::step][:12]
                if not any(_on_land(proj, grid, doc, abbrs, lon, lat, iso) >= 0 for lon, lat in sample):
                    continue
                simp = line[:: max(1, len(line) // 18)]
                if simp[-1] != line[-1]:
                    simp.append(line[-1])
                bags[iso].append({"cls": cls, "pts": [[round(x, 3), round(y, 3)] for x, y in simp[:24]]})
                break
    out = {}
    for iso, rows in bags.items():
        rows.sort(key=lambda r: r["cls"])
        out[iso] = rows[:cap]
        print(f"    {iso} {kind}: {len(out[iso])} lines")
    return out


def _points(url: str, rel: str):
    return load_geojson(_get(url, rel))


def _ports(proj, grid, doc, abbrs):
    features = _points(f"{NE}/ne_10m_ports.geojson", "natural_earth/ne_10m_ports.geojson")
    bags = {iso: [] for iso in COUNTRIES}
    for f in features:
        p = f.get("properties") or {}
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        name = str(_prop(p, "name", "NAME") or "").strip()
        if not name:
            continue
        for iso in COUNTRIES:
            if _on_land(proj, grid, doc, abbrs, lon, lat, iso) < 0:
                # A quay often sits on the water hex beside the country.
                x, y = proj.project(lon, lat)
                cell = grid.cell_at(x, y)
                if cell < 0:
                    continue
                near = any(
                    (j := grid.neighbours(cell)[k] if False else n) and not doc["water"][n] and doc["owner"][n] >= 0 and abbrs[doc["owner"][n]] == iso
                    for k, n in enumerate(grid.neighbours(cell))
                ) if False else False
                near = False
                for n in grid.neighbours(cell):
                    if doc["water"][n]:
                        continue
                    idx = doc["owner"][n]
                    if idx >= 0 and abbrs[idx] == iso:
                        near = True
                        break
                if not near and not (cell >= 0 and not doc["water"][cell] and doc["owner"][cell] >= 0 and abbrs[doc["owner"][cell]] == iso):
                    continue
            rank = int(_num(_prop(p, "scalerank")) or 9)
            bags[iso].append({"name": name, "lon": round(lon, 4), "lat": round(lat, 4), "scalerank": rank, "coastal": True})
            break
    out = {}
    for iso, rows in bags.items():
        rows.sort(key=lambda r: r["scalerank"])
        kept = []
        for i, r in enumerate(rows[:30], start=1):
            r = dict(r)
            r["rank"] = i
            r.pop("scalerank", None)
            kept.append(r)
        if not kept:
            raise SystemExit(f"no Natural Earth ports on {iso}")
        out[iso] = kept
    return out


def _airports(proj, grid, doc, abbrs):
    path = _get("https://davidmegginson.github.io/ourairports-data/airports.csv", "ourairports/airports.csv")
    civil = {iso: [] for iso in COUNTRIES}
    mil = {iso: [] for iso in COUNTRIES}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            iso2 = (row.get("iso_country") or "").upper()
            iso = next((i for i, code in ISO2.items() if code == iso2), None)
            if not iso:
                continue
            lon, lat = _num(row.get("longitude_deg")), _num(row.get("latitude_deg"))
            if lon is None or lat is None:
                continue
            kind = row.get("type") or ""
            name = (row.get("name") or "").strip()
            if not name or kind == "closed":
                continue
            rec = {"name": name, "lon": round(lon, 4), "lat": round(lat, 4)}
            # OurAirports leaves most air bases as large, medium or small airports.
            # The published name is what marks them: "air base", "air force base",
            # a Canadian "CFB …", or an RAF station. A closed field is already skipped.
            low = name.lower()
            named_base = (
                "air base" in low or "airbase" in low or "air force base" in low
                or "naval air" in low
                or low.startswith("raf ") or " raf " in low
                or low.startswith("cfb ") or " cfb " in low
            )
            if kind == "military" or (named_base and kind not in {"heliport", "balloonport", "seaplane_base"}):
                mil[iso].append(rec)
            elif kind == "large_airport":
                civil[iso].append({**rec, "tier": 0})
            elif kind == "medium_airport":
                civil[iso].append({**rec, "tier": 1})
    airports, bases = {}, {}
    for iso in COUNTRIES:
        rows = sorted(civil[iso], key=lambda r: r["tier"])[:35]
        if not rows:
            raise SystemExit(f"OurAirports has no large or medium airports in {iso}")
        for i, r in enumerate(rows, start=1):
            r["rank"] = i
        airports[iso] = rows
        inst = []
        for i, r in enumerate(mil[iso][:40]):
            inst.append({
                "id": _slug(iso, r["name"]) + f"-{i}",
                "name": r["name"],
                "component": "air_force",
                "joint": False,
                "status": "act",
                "tier": "base",
                "curated": False,
                "lon": r["lon"],
                "lat": r["lat"],
                "note": "Military airfield published by OurAirports. Not an order of battle and not a DoD inventory.",
            })
        if not inst:
            raise SystemExit(f"OurAirports has no military airfields in {iso}")
        bases[iso] = inst
        print(f"    {iso}: {len(rows)} airports, {len(inst)} military airfields")
    return airports, bases


def _plants():
    path = _get(
        "https://raw.githubusercontent.com/wri/global-power-plant-database/master/output_database/global_power_plant_database.csv",
        "gppd/global_power_plant_database.csv",
    )
    bags = {iso: [] for iso in COUNTRIES}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            iso = (row.get("country") or "").upper()
            if iso not in bags:
                continue
            cap = _num(row.get("capacity_mw"))
            lon, lat = _num(row.get("longitude")), _num(row.get("latitude"))
            if not cap or lon is None or lat is None:
                continue
            fuel = row.get("primary_fuel") or "Other"
            kind = FUELS.get(fuel, ("other", "Other", "#8a8175"))
            bags[iso].append({
                "type": kind[0], "name": row.get("name") or fuel, "lon": round(lon, 4), "lat": round(lat, 4),
                "value": cap, "detail": f"{fuel}, {cap:g} MW", "fuel": fuel,
            })
    out = {}
    types = {}
    for iso, rows in bags.items():
        rows.sort(key=lambda r: r["value"], reverse=True)
        kept = rows[:80]
        if not kept:
            raise SystemExit(f"Global Power Plant Database has no plants in {iso}")
        present = []
        seen = set()
        for r in kept:
            r.pop("fuel", None)
            if r["type"] in seen:
                continue
            seen.add(r["type"])
            label = next(v for v in FUELS.values() if v[0] == r["type"]) if r["type"] != "other" else ("other", "Other", "#8a8175")
            present.append({
                "id": label[0], "name": label[1], "unit": "MW", "category": "energy",
                "color": label[2], "source": "gppd",
                "description": "Nameplate capacity of a power station (Global Power Plant Database).",
            })
        out[iso] = kept
        types[iso] = present
        print(f"    {iso}: {len(kept)} power stations")
    return out, types


def _wonders():
    path = _get("https://whc.unesco.org/en/list/xml", "unesco/list.xml")
    root = ET.parse(path).getroot()
    bags = {iso: [] for iso in COUNTRIES}
    want = {v.lower(): k for k, v in ISO2.items()}
    for row in root.findall("row"):
        name = (row.findtext("site") or "").strip()
        if not name:
            continue
        cat = (row.findtext("category") or "").strip().lower()
        kind = "natural" if cat == "natural" else "landmark"
        ident = (row.findtext("id_number") or name).strip()
        for poi in row.findall("./geolocations/poi"):
            iso = want.get((poi.findtext("iso2") or "").strip().lower())
            if not iso:
                continue
            lon, lat = _num(poi.findtext("longitude")), _num(poi.findtext("latitude"))
            if lon is None or lat is None:
                continue
            bags[iso].append({
                "id": f"whc-{ident}", "name": name, "short": name, "kind": kind,
                "lon": round(lon, 4), "lat": round(lat, 4),
                "rule": "UNESCO World Heritage List",
            })
            break
    out = {}
    for iso, rows in bags.items():
        seen = set()
        kept = []
        for i, r in enumerate(rows):
            if r["name"] in seen:
                continue
            seen.add(r["name"])
            r["rank"] = len(kept) + 1
            kept.append(r)
            if len(kept) >= 24:
                break
        if not kept:
            raise SystemExit(f"UNESCO list has no sites in {iso}")
        out[iso] = kept
        print(f"    {iso}: {len(kept)} world heritage sites")
    return out


# Newest preview year first. A reporter that has not published that year
# (Russia has no 2023 or 2022 goods totals in the preview) keeps the latest
# year that does have a total. The figure is still that country's own.
TRADE_YEARS = (2023, 2022, 2021)


def _published_export(iso: str, code: int, piso: str):
    for year in TRADE_YEARS:
        url = (
            "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
            f"?reporterCode={REPORTER[iso]}&period={year}&partnerCode={code}"
            "&cmdCode=TOTAL&flowCode=X&motCode=0"
        )
        path = _get_comtrade(url, f"comtrade/{iso}_{piso}_{year}.json")
        doc = json.loads(path.read_text())
        data = doc.get("data") or []
        if not data:
            continue
        rec = data[0]
        val = _num(rec.get("primaryValue"))
        if val is None:
            for k, v in rec.items():
                if "value" in k.lower() or k.lower().endswith("usd"):
                    val = _num(v)
                    if val:
                        break
        if not val or val <= 0:
            continue
        # primaryValue is US dollars, including a total under $100 million.
        return year, val / 1e6
    return None


def _trade(abbrs_set: set[str]):
    out = {}
    for iso in COUNTRIES:
        rows = []
        for code, piso, lon, lat, name in PARTNERS:
            if piso == iso or piso not in abbrs_set:
                continue
            published = _published_export(iso, code, piso)
            if published is None:
                continue
            year, musd = published
            rows.append({
                "a": iso, "b": piso, "partner": name,
                "value_musd": round(musd, 1),
                "from": list(CAPITAL[iso]), "to": [lon, lat], "toIso": piso,
                "top_mode": "other",
                "year": year,
                "note": f"Goods exports, UN Comtrade {year}. The arc is a drawing aid between capitals, not a shipping lane.",
            })
        rows.sort(key=lambda r: r["value_musd"], reverse=True)
        kept = rows[:8]
        if not kept:
            raise SystemExit(f"UN Comtrade returned no export totals for {iso} in {', '.join(str(y) for y in TRADE_YEARS)}")
        for i, r in enumerate(kept, start=1):
            r["rank"] = i
        years = sorted({r["year"] for r in kept})
        label = str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"
        out[iso] = {"routes": kept, "vintage": f"UN Comtrade {label} annual goods exports"}
        print(
            f"    {iso}: {len(kept)} export partners, top {kept[0]['partner']} "
            f"${kept[0]['value_musd']:.0f}M ({kept[0]['year']})"
        )
    return out


def _yield_style() -> dict:
    nation = json.loads((WEB_DATA / "nation.json").read_text())
    return {y["key"]: {k: y[k] for k in ("label", "color", "icon", "emoji", "unit") if k in y} for y in nation["yields"]}


def _nation(iso, gdp, pop, uem, table, style):
    food = _workers(table, iso, "ECO_ISIC4_A")
    production = _workers(table, iso, "ECO_ISIC4_B", "ECO_ISIC4_C", "ECO_ISIC4_F")
    science = _workers(table, iso, "ECO_ISIC4_M", "ECO_ISIC4_J")
    culture = _workers(table, iso, "ECO_ISIC4_R")
    employed = _workers(table, iso, "ECO_SECTOR_TOTAL")
    jobs = {
        "agriculture": food,
        "mining": _workers(table, iso, "ECO_ISIC4_B"),
        "manufacturing": _workers(table, iso, "ECO_ISIC4_C"),
        "construction": _workers(table, iso, "ECO_ISIC4_F"),
        "professional": _workers(table, iso, "ECO_ISIC4_M"),
        "information": _workers(table, iso, "ECO_ISIC4_J"),
        "arts": culture,
    }
    gy, g = gdp[iso]
    py, p = pop[iso]
    uy, u = uem[iso]
    defs = {
        "food": "Workers in agriculture, forestry and fishing (ISIC Rev. 4 section A). ILO modelled estimates for 2024, indicator EMP_2EMP_SEX_ECO_NB_A, counted as people. Not an ACS figure.",
        "production": "Workers in mining and quarrying, manufacturing, and construction (ISIC B, C and F). Utilities are not included. ILO modelled estimates for 2024.",
        "gold": f"Gross domestic product in current US dollars (World Bank WDI NY.GDP.MKTP.CD, {gy}), counted where the work is done.",
        "science": "Workers in professional, scientific and technical activities and in information and communication (ISIC M and J). ILO modelled estimates for 2024.",
        "culture": "Workers in arts, entertainment and recreation (ISIC R only). Other services are not included. ILO modelled estimates for 2024.",
    }
    yields = []
    for key in ("food", "production", "gold", "science", "culture"):
        y = dict(style[key])
        y["key"] = key
        y["description"] = defs[key]
        if key == "gold":
            y["unit"] = "usd"
        yields.append(y)
    name = PLACE[iso]
    return {
        "year": py,
        "gdp_vintage": f"World Bank WDI NY.GDP.MKTP.CD, {gy}",
        "gdp_source": "world_bank_wdi",
        "vintage": "ILO modelled estimates for 2024 (employment); World Bank WDI, updated 2026-11-11 (population, unemployment)",
        "place_name": name,
        "population_note": f"Residents of {name} (World Bank WDI SP.POP.TOTL, {py}).",
        "unemployment_note": (
            f"Unemployment in {name}: unemployed ÷ labour force "
            f"(World Bank WDI SL.UEM.TOTL.ZS, ILO modelled estimate, {uy})."
        ),
        "panel_foot": (
            f"{name}. Source: World Bank WDI (population {py}, GDP {gy}, unemployment {uy}); "
            f"ILO modelled estimates for 2024 (employment by ISIC section). {OMITTED}"
        ),
        "city_view_foot": (
            f"Sources: World Bank WDI (population {py}, GDP {gy}); ILO modelled estimates for 2024, for national employment. "
            f"City industry, income, rent and county tables are not published in this build. {OMITTED}"
        ),
        "advisor_note": (
            f"Figures for {name} are World Bank WDI (population, GDP, unemployment) and ILO modelled estimates "
            f"(employment by industry). {OMITTED}"
        ),
        "advisor_source_ids": ["world_bank_wdi", "ilo_modelled", "natural_earth", "gppd", "ourairports", "unesco", "comtrade", "omitted"],
        "advisor_caveats": [
            f"GDP is World Bank WDI NY.GDP.MKTP.CD for {gy}, current dollars, counted where the work is done.",
            "Employment is the ILO modelled estimates for 2024. Food is ISIC A; Production is B+C+F; Science is M+J; Culture is R.",
            OMITTED,
        ],
        "industries": {
            "agriculture": "Agriculture, forestry and fishing (ISIC A)",
            "mining": "Mining and quarrying (ISIC B)",
            "manufacturing": "Manufacturing (ISIC C)",
            "construction": "Construction (ISIC F)",
            "professional": "Professional, scientific and technical activities (ISIC M)",
            "information": "Information and communication (ISIC J)",
            "arts": "Arts, entertainment and recreation (ISIC R)",
        },
        "nation": {
            "name": name,
            "population": p,
            "employed": employed,
            "unemployment": u / 100.0,
            "gdp": g,
            "gdp_year": gy,
            "yields": {"food": food, "production": production, "gold": g, "science": science, "culture": culture},
            "jobs": jobs,
        },
        "yields": yields,
    }


def _sources():
    manifest = read_manifest(SOURCE)
    def files(pred):
        return [
            {"url": m["url"], "retrieved": m["retrieved"], "bytes": m["bytes"], "sha256": m["sha256"]}
            for name, m in sorted(manifest.items()) if pred(name)
        ]
    return [
        {
            "id": "world_bank_wdi",
            "title": "World Bank World Development Indicators",
            "publisher": "World Bank",
            "homepage": "https://data.worldbank.org/",
            "license": "CC BY 4.0",
            "vintage": "November 2026 update",
            "description": "Population (SP.POP.TOTL), GDP in current US dollars (NY.GDP.MKTP.CD) and the unemployment rate (SL.UEM.TOTL.ZS, an ILO modelled estimate republished by the World Bank).",
            "files": files(lambda n: n.startswith("worldbank/")),
        },
        {
            "id": "ilo_modelled",
            "title": "ILO modelled estimates of employment by economic activity",
            "publisher": "International Labour Organization",
            "homepage": "https://ilostat.ilo.org/databases/iloest/",
            "license": "CC BY 4.0",
            "vintage": "2024",
            "description": "Employed people by ISIC Rev. 4 section (indicator EMP_2EMP_SEX_ECO_NB_A), both sexes, in thousands. Food is section A, Production is B+C+F, Science is M+J, Culture is R. These are modelled estimates, not a national census.",
            "files": files(lambda n: n.startswith("ilo/")),
        },
        {
            "id": "natural_earth",
            "title": "Natural Earth populated places, admin-1, roads, railroads and ports",
            "publisher": "Natural Earth",
            "homepage": "https://www.naturalearthdata.com/",
            "license": "Public domain",
            "vintage": "natural-earth-vector v5.1.2",
            "description": "City locations and populations, first-level regions, major roads, railroads and ports. Roads and railroads are drawn as hex links, a map-art simplification of the published lines.",
            "files": files(lambda n: n.startswith("natural_earth/")),
        },
        {
            "id": "gppd",
            "title": "Global Power Plant Database",
            "publisher": "World Resources Institute",
            "homepage": "https://datasets.wri.org/datasets/global-power-plant-database",
            "license": "CC BY 4.0",
            "vintage": "1.3.0",
            "description": "Power stations and their nameplate capacity in megawatts, by fuel.",
            "files": files(lambda n: n.startswith("gppd/")),
        },
        {
            "id": "ourairports",
            "title": "OurAirports",
            "publisher": "OurAirports",
            "homepage": "https://ourairports.com/data/",
            "license": "Public domain",
            "vintage": "airports.csv",
            "description": "Large and medium civil airports, and military airfields. The military layer is these airfields only. It is not an order of battle.",
            "files": files(lambda n: n.startswith("ourairports/")),
        },
        {
            "id": "unesco",
            "title": "UNESCO World Heritage List",
            "publisher": "UNESCO World Heritage Centre",
            "homepage": "https://whc.unesco.org/en/list/",
            "license": "UNESCO terms; site names and coordinates from the public list",
            "vintage": "World Heritage List XML",
            "description": "Inscribed cultural and natural sites. A site that sits in this country uses the coordinate UNESCO publishes for that country.",
            "files": files(lambda n: n.startswith("unesco/")),
        },
        {
            "id": "comtrade",
            "title": "UN Comtrade goods exports",
            "publisher": "United Nations Statistics Division",
            "homepage": "https://comtradeplus.un.org/",
            "license": "UN Comtrade terms of use",
            "vintage": "Annual HS total exports, latest preview year published in 2021–2023",
            "description": "Merchandise export value to selected partners. The line on the map is a drawing aid between capitals, the same kind of aid the US freight layer uses. It is not a measured route.",
            "files": files(lambda n: n.startswith("comtrade/")),
        },
        {
            "id": "omitted",
            "title": "Series omitted because this country has no public counterpart",
            "publisher": "This map",
            "homepage": "https://www.naturalearthdata.com/",
            "license": "n/a",
            "vintage": "",
            "description": OMITTED,
            "files": [],
        },
    ]


def _write(iso: str, name: str, doc) -> None:
    path = WEB_DATA / "countries" / iso.lower() / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    print(f"    wrote {path.relative_to(WEB_DATA)} ({path.stat().st_size / 1e6:.2f} MB)")


def build() -> None:
    print("    economies: downloading published statistics")
    doc, proj, grid, abbrs = _load_globe()
    gdp, pop, uem = _wb("NY.GDP.MKTP.CD"), _wb("SP.POP.TOTL"), _wb("SL.UEM.TOTL.ZS")
    table = _ilo()
    style = _yield_style()
    regions = _regions(doc, proj, grid, abbrs)
    cities = _cities(regions, proj, grid, doc, abbrs)
    roads = _lines("roads", proj, grid, doc, abbrs, lambda t: 1 if "Major" in t else (2 if "Secondary" in t else None), 160)
    rail = _lines("railroads", proj, grid, doc, abbrs, lambda t: None if "Ferry" in t else 1, 140)
    ports = _ports(proj, grid, doc, abbrs)
    airports, bases = _airports(proj, grid, doc, abbrs)
    plants, types = _plants()
    wonders = _wonders()
    trade = _trade(set(abbrs))
    sources = _sources()
    for iso in COUNTRIES:
        nation = _nation(iso, gdp, pop, uem, table, style)
        _write(iso, "nation", nation)
        _write(iso, "cities", cities[iso])
        slim_states = []
        for row in regions[iso]:
            slim_states.append({k: v for k, v in row.items() if k != "_set"})
        _write(iso, "states", slim_states)
        _write(iso, "lenses", {
            "vintage": "Natural Earth 1:10m populated places",
            "groups": [{"id": "people", "name": "People"}],
            "lenses": [{
                "id": "density",
                "name": "City population",
                "group": "people",
                "format": "int",
                "scale": "log",
                "unit": "residents",
                "description": "Population of the Natural Earth place on this hex. Hexes with no mapped city are empty. This is not a census density surface.",
                "source": "natural_earth",
                "ramp": ["#d6e6f5", "#6aa2d6", "#1d4e89"],
            }],
        })
        _write(iso, "sources", sources)
        _write(iso, "resources", {"types": types[iso], "items": plants[iso], "summary": {}})
        _write(iso, "infrastructure", {
            "vintage": "Natural Earth 1:10m roads, railroads and ports; OurAirports",
            "roads": roads[iso], "rail": rail[iso], "ports": ports[iso], "airports": airports[iso],
        })
        _write(iso, "military", {
            "vintage": "OurAirports military airfields",
            "installations": bases[iso],
            "note": "Airfields only. DoD personnel and installation inventories are not republished here.",
        })
        _write(iso, "wonders", {"vintage": "UNESCO World Heritage List", "wonders": wonders[iso]})
        _write(iso, "trade", {
            "vintage": trade[iso]["vintage"],
            "routes": trade[iso]["routes"],
            "rule": "Selected bilateral goods-export totals. Arcs are drawing aids between capitals, not measured routes. FAF5 domestic freight is a US series and is not used.",
        })
        y = nation["nation"]["yields"]
        print(f"    {iso} yields food {y['food']} production {y['production']} gold {y['gold']:.0f} science {y['science']} culture {y['culture']}")
