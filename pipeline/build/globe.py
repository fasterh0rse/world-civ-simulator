"""The world as a hex map: countries, relief, lakes and major rivers. No statistics yet.

Same contract as world.json (per-cell arrays, map kilometres, y down) plus
``scope: "world"``. Cities, yields, counties and lenses are left empty on purpose.
"""

from __future__ import annotations

import math
from array import array
from collections import Counter

from ..core.geo import lines_in_window, rings_in_window, world_projection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim_payload, save_interim, write_web
from ..sources import BY_ID
from .world import (
    COAST,
    COAST_DEPTH_M,
    FLAT,
    FOREIGN,
    HILLS,
    LAKE,
    LAND,
    LAND_MIN_ALT_M,
    MOUNTAINS,
    OCEAN,
    PEAKS,
    WATER,
    classify_relief,
    clip_polyline,
    is_valley_floor,
    join_lines,
    majority,
    simplify,
)

REQUIRES = ["natural_earth_globe", "etopo_globe"]
PRODUCES = ["_globe", "globe.json"]

# 40 km corner-to-centre: about 4,200 km² a hex, ~120k hexes for the globe.
# The US map stays at 25 km. Coarse enough to ship, fine enough to read a country.
HEX_RADIUS_KM = 40.0
RASTER_KM = 6.0  # country/lake mask. A country smaller than this can disappear.
RIVER_RANK_MAX = 5  # Natural Earth scalerank; 1 is the biggest river
ICE = 11
# Behrmann-style cylindrical equal-area. The cut is the antimeridian (lon0 = 0).
LAT_S = 30.0
LON0 = 0.0


def _mean_std(st):
    n, s1, s2 = st
    if not n:
        return None, None
    m = s1 / n
    return m, math.sqrt(max(0.0, s2 / n - m * m))


def _area(rings) -> float:
    total = 0.0
    for ring in rings:
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            total += x0 * y1 - x1 * y0
    return abs(total) / 2


def rasterize(draws: list[tuple[int, list]], width: float, height: float, cell: float):
    """Even-odd fill of (id, rings) into a short array. Later draws overwrite earlier ones."""
    cols = max(1, math.ceil(width / cell))
    rows = max(1, math.ceil(height / cell))
    grid = array("h", [-1] * (cols * rows))
    for sid, rings in draws:
        buckets: list[list[float]] = [[] for _ in range(rows)]
        for ring in rings:
            if len(ring) < 3:
                continue
            seq = ring if ring[0] == ring[-1] else list(ring) + [ring[0]]
            for (x0, y0), (x1, y1) in zip(seq, seq[1:]):
                if y0 == y1:
                    continue
                y_lo, y_hi = (y0, y1) if y0 < y1 else (y1, y0)
                # Scanline through each cell centre, lower edge included, upper excluded.
                r0 = max(0, math.ceil(y_lo / cell - 0.5 - 1e-9))
                r1 = min(rows - 1, math.floor((y_hi - 1e-9) / cell - 0.5))
                dy = y1 - y0
                for r in range(r0, r1 + 1):
                    t = ((r + 0.5) * cell - y0) / dy
                    buckets[r].append(x0 + t * (x1 - x0))
        for r, xs in enumerate(buckets):
            if len(xs) < 2:
                continue
            xs.sort()
            base = r * cols
            for a, b in zip(xs[0::2], xs[1::2]):
                c0 = max(0, math.ceil(a / cell - 0.5 - 1e-9))
                c1 = min(cols - 1, math.floor((b - 1e-9) / cell - 0.5))
                for c in range(c0, c1 + 1):
                    grid[base + c] = sid
    return grid, cols, rows


def _at(grid, cols: int, rows: int, cell: float, x: float, y: float) -> int:
    c = math.floor(x / cell)
    r = math.floor(y / cell)
    if c < 0 or r < 0 or c >= cols or r >= rows:
        return -1
    return grid[r * cols + c]


def _project_rings(rings, proj) -> list[list[tuple[float, float]]]:
    out = []
    for ring in rings:
        for part in rings_in_window(ring, proj.lon0):
            mapped = [proj.project(lon, lat, wrap=False) for lon, lat in part]
            if len(mapped) >= 3:
                out.append(mapped)
    return out


def build() -> None:
    ne_payload = load_interim_payload("natural_earth_globe")
    etopo_payload = load_interim_payload("etopo_globe")
    ne = ne_payload["data"]
    etopo = etopo_payload["data"]
    proj, width, height = world_projection(LAT_S, LON0)
    grid = HexGrid.covering(width, height, HEX_RADIUS_KM)
    print(f"    grid {grid.cols}×{grid.rows} = {grid.size} hexes of {HEX_RADIUS_KM:g} km")

    countries = []
    for c in ne["countries"]:
        rings = _project_rings(c["rings"], proj)
        if rings:
            countries.append({"iso": c["iso"], "name": c["name"], "rings": rings, "area": _area(rings)})
    countries.sort(key=lambda c: c["name"])
    for i, c in enumerate(countries):
        c["id"] = i
    # Large countries first so a small enclave (Lesotho, San Marino) wins its cells.
    draw = sorted(countries, key=lambda c: -c["area"])
    land_grid, lcols, lrows = rasterize([(c["id"], c["rings"]) for c in draw], width, height, RASTER_KM)

    lake_rings = []
    for lake in ne["lakes"]:
        lake_rings.extend(_project_rings(lake["rings"], proj))
    lake_grid, kcols, krows = rasterize([(1, lake_rings)], width, height, RASTER_KM)
    print(f"    {len(countries)} country polygons, {len(ne['lakes'])} lakes, raster {lcols}×{lrows} at {RASTER_KM:g} km")

    # --- elevation -------------------------------------------------------------------------------
    n = grid.size
    stats_all = [[0, 0.0, 0.0] for _ in range(n)]
    stats_land = [[0, 0.0, 0.0] for _ in range(n)]
    samples_land: list[list[float]] = [[] for _ in range(n)]
    below_sea = [0] * n
    below_sum = [0.0] * n
    west, north, dlon = etopo["west"], etopo["north"], etopo["dlon"]
    ecols = etopo["cols"]
    alts = etopo["alt"]
    for r in range(etopo["rows"]):
        lat = north - r * dlon
        base = r * ecols
        for c in range(ecols):
            alt = alts[base + c]
            if alt is None:
                continue
            i = grid.cell_at(*proj(west + c * dlon, lat))
            if i < 0:
                continue
            if alt < 0:
                below_sea[i] += 1
                below_sum[i] += alt
            targets = (stats_all[i], stats_land[i]) if alt >= LAND_MIN_ALT_M else (stats_all[i],)
            for st in targets:
                st[0] += 1
                st[1] += alt
                st[2] += alt * alt
            if alt >= LAND_MIN_ALT_M:
                samples_land[i].append(alt)

    def sea_share(i):
        return below_sea[i] / stats_all[i][0] if stats_all[i][0] else 0.0

    # --- ownership: centre, plus six points toward the corners -----------------------------------
    offsets = [(0.0, 0.0)] + [
        (0.6 * HEX_RADIUS_KM * math.cos(math.radians(60 * k - 30)),
         0.6 * HEX_RADIUS_KM * math.sin(math.radians(60 * k - 30)))
        for k in range(6)
    ]
    owner = [WATER] * n
    water = [OCEAN] * n
    for i in range(n):
        cx, cy = grid.center(*grid.col_row(i))
        kinds = []
        for dx, dy in offsets:
            x, y = cx + dx, cy + dy
            if _at(lake_grid, kcols, krows, RASTER_KM, x, y) == 1:
                kinds.append("lake")
            else:
                cid = _at(land_grid, lcols, lrows, RASTER_KM, x, y)
                kinds.append(cid if cid >= 0 else "sea")
        land_ids = [k for k in kinds if isinstance(k, int)]
        centre = kinds[0]
        m_all, _ = _mean_std(stats_all[i])
        above = m_all is not None and m_all > 0 and sea_share(i) < 0.5
        if isinstance(centre, int):
            owner[i], water[i] = centre, LAND
        elif len(land_ids) * 2 > len(kinds):
            owner[i], water[i] = majority(land_ids, land_ids[0]), LAND
        elif "lake" in kinds and (centre == "lake" or kinds.count("lake") >= kinds.count("sea")) and (m_all is None or m_all > -40):
            water[i] = LAKE
        elif above:
            owner[i], water[i] = FOREIGN, LAND  # island or ice the 1:50m outlines miss
        # else: ocean

    slivers = 0
    for i in range(n):
        if water[i] != OCEAN:
            continue
        m, _ = _mean_std(stats_all[i])
        land_nb = [owner[j] for j in grid.neighbours(i) if water[j] == LAND]
        if m is not None and m > 0 and sea_share(i) < 0.5 and len(land_nb) >= 4:
            owner[i], water[i] = Counter(land_nb).most_common(1)[0][0], LAND
            slivers += 1
    print(f"    {slivers} sliver water hexes turned into land")

    # The south pole sits inside Antarctica even when the outline stops at the coast.
    ata = next((c["id"] for c in countries if c["iso"] == "ATA"), None)
    filled_pole = 0
    if ata is not None:
        for i in range(n):
            if owner[i] != FOREIGN or water[i] != LAND:
                continue
            _, lat = proj.inverse(*grid.center(*grid.col_row(i)))
            if lat <= -60:
                owner[i] = ata
                filled_pole += 1
        if filled_pole:
            print(f"    {filled_pole} Antarctic hexes outside the outline given to Antarctica")

    # A coastal hex can miss the 6 km raster and stay unclaimed even though it is land.
    # Give it to the neighbouring country when every owned land neighbour agrees.
    reassigned = 0
    for i in range(n):
        if owner[i] != FOREIGN or water[i] != LAND:
            continue
        agreed = {owner[j] for j in grid.neighbours(i) if water[j] == LAND and owner[j] >= 0}
        owned_n = sum(1 for j in grid.neighbours(i) if water[j] == LAND and owner[j] >= 0)
        if owned_n >= 3 and len(agreed) == 1:
            owner[i] = agreed.pop()
            reassigned += 1
    if reassigned:
        print(f"    {reassigned} coastal hexes given to the neighbouring country")

    # --- elevation, relief, coast, polar ice stand-in --------------------------------------------
    elev = [0] * n
    elev_max = [0] * n
    relief = [FLAT] * n
    cover = [0] * n
    no_elev = 0
    for i in range(n):
        if water[i] == LAND:
            _, lat = proj.inverse(*grid.center(*grid.col_row(i)))
            m, sd = _mean_std(stats_land[i])
            if m is None:
                m, sd = _mean_std(stats_all[i])
                m = None if m is None else max(m, 0.0)
            if m is None:
                no_elev += 1
                # The pole row can miss the ETOPO sample and would otherwise paint as green lowland.
                if lat <= -60:
                    cover[i] = ICE
                continue
            elev[i] = round(m)
            relief[i] = classify_relief(max(m, 0.0), sd or 0.0)
            if relief[i] in (HILLS, MOUNTAINS) and is_valley_floor(samples_land[i]):
                relief[i] -= 1
            if samples_land[i]:
                elev_max[i] = max(0, round(max(samples_land[i])))
            # Not a land-cover measurement: low Antarctica would otherwise read as green lowland.
            if lat <= -60 or (lat >= 60 and elev[i] >= 800) or (lat >= 75 and elev[i] >= 200):
                cover[i] = ICE
        else:
            m, _ = _mean_std(stats_all[i])
            if m is None:
                no_elev += 1
                elev[i] = -4000
            elif water[i] != LAKE and below_sea[i]:
                elev[i] = round(below_sum[i] / below_sea[i])
            else:
                elev[i] = min(round(m), 0)
            if water[i] == OCEAN:
                near_land = any(water[j] == LAND for j in grid.neighbours(i))
                water[i] = COAST if near_land or elev[i] > COAST_DEPTH_M else OCEAN
    print(f"    {no_elev} hexes without elevation samples")

    # Drop countries that won no hex (Monaco, and anything smaller than the raster).
    used = sorted({o for o in owner if o >= 0})
    remap = {old: new for new, old in enumerate(used)}
    dropped = [c["name"] for c in countries if c["id"] not in remap]
    owner = [remap[o] if o >= 0 else o for o in owner]
    kept = [countries[i] for i in used]
    print(f"    {len(kept)} countries on the map; {len(dropped)} with no hex: {', '.join(dropped[:12])}"
          f"{'…' if len(dropped) > 12 else ''}")

    # --- rivers -----------------------------------------------------------------------------------
    by_river: dict[tuple, list] = {}
    anon = 0
    for r in ne["rivers"]:
        rank = r.get("rank") if r.get("rank") is not None else 10
        if rank > RIVER_RANK_MAX:
            continue
        if (r.get("featurecla") or "").startswith("Lake Centerline"):
            continue
        # Unnamed lines must not be welded to each other just because two ends touch.
        name = r.get("name")
        if not name:
            anon += 1
            name = f"#{anon}"
        parts = []
        for piece in lines_in_window(r["line"], proj.lon0):
            mapped = [proj.project(lon, lat, wrap=False) for lon, lat in piece]
            parts.extend(clip_polyline(mapped, width, height))
        by_river.setdefault((name, rank), []).extend(parts)
    rivers = []
    for (name, rank), parts in by_river.items():
        for piece in join_lines(parts):
            if sum(math.dist(a, b) for a, b in zip(piece, piece[1:])) < 30:
                continue
            pts = simplify(piece, 12.0)
            if len(pts) >= 2:
                rivers.append({"name": None if str(name).startswith("#") else name, "rank": rank,
                            "pts": [round(v, 1) for p in pts for v in p]})
    print(f"    {len(rivers)} river pieces (scalerank ≤ {RIVER_RANK_MAX})")

    states_out = []
    seen_abbr = set()
    for c in kept:
        iso = c["iso"] if c["iso"] and c["iso"] != "-99" else c["name"][:3].upper()
        abbr = iso
        n_try = 2
        while abbr in seen_abbr:
            abbr = f"{iso[:2]}{n_try}"
            n_try += 1
        seen_abbr.add(abbr)
        states_out.append({"fips": abbr, "abbr": abbr, "name": c["name"]})

    tables = {
        "water": [
            {"id": LAND, "name": "Land", "rule": "Inside a Natural Earth 1:50m country (or a lake-free island the elevation says is land)."},
            {"id": OCEAN, "name": "Ocean", "color": "#1b4266", "rule": "Sea deeper than 200 m and not next to land."},
            {"id": COAST, "name": "Coast", "color": "#2d6d97", "rule": "Sea next to a land hex, or shallower than 200 m."},
            {"id": LAKE, "name": "Lake", "color": "#3a80b0", "rule": "Inside a Natural Earth 1:50m lake."},
        ],
        "relief": [
            {"id": FLAT, "name": "Flat", "rule": "Elevation standard deviation inside the hex under 85 m."},
            {"id": HILLS, "name": "Hills", "rule": "Elevation standard deviation ≥ 85 m."},
            {"id": MOUNTAINS, "name": "Mountains", "rule": "Elevation standard deviation ≥ 260 m, or mean elevation ≥ 2,300 m."},
            {"id": PEAKS, "name": "Peaks", "rule": "Mean elevation ≥ 2,700 m."},
        ],
        "cover": [
            {"id": 0, "key": "none", "name": "Unclassified", "rule": "No land-cover dataset on the world map yet. Colour comes from elevation."},
            {"id": ICE, "key": "ice", "name": "Ice & snow", "color": "#e8eef2",
             "rule": "A stand-in, not a measurement: land south of 60°S, or northern land that is high (so Antarctica and Greenland read as ice rather than forest)."},
        ],
        "notes": {
            "water": "Countries and lakes are Natural Earth 1:50m, rasterised at 6 km and sampled at 7 points per hex. "
            "A country smaller than that raster (Monaco, the Vatican) may have no hex.",
            "relief": "ETOPO1 ice surface, one sample about every 28 km. The same thresholds as the US map.",
            "cover": "There is no world land-cover layer yet. Ice is only the polar stand-in above.",
        },
    }
    bibliography = []
    for sid, vintage in (("natural_earth_globe", ne_payload.get("vintage")), ("etopo_globe", etopo_payload.get("vintage"))):
        info = BY_ID[sid].info.to_dict()
        bibliography.append({**info, "vintage": vintage, "files": []})

    doc = {
        "version": 2,
        "scope": "world",
        "vintage": "Natural Earth 1:50m · ETOPO1",
        "grid": grid.to_dict(),
        "width": round(width, 1),
        "height": round(height, 1),
        "margin": 0,
        "projection": proj.to_dict(),
        "owner": owner,
        "county": [-1] * n,
        "elev": elev,
        "elev_max": elev_max,
        "water": water,
        "relief": relief,
        "cover": cover,
        "tables": tables,
        "states": states_out,
        "counties": [],
        "rivers": rivers,
        "bibliography": bibliography,
    }
    write_web("globe.json", doc)
    save_interim("_globe", {
        "grid": grid.to_dict(),
        "projection": proj.to_dict(),
        "width": width,
        "height": height,
        "owner": owner,
        "water": water,
        "countries": [s["fips"] for s in states_out],
    })


def check(web_dir) -> list[tuple[str, str]]:
    """globe.json is optional for the US site. When present, it must be a world-shaped hex map."""
    import json
    from pathlib import Path

    path = Path(web_dir) / "globe.json"
    if not path.exists():
        return [("NOTE", "globe.json missing (world map not built)")]
    try:
        doc = json.loads(path.read_text())
    except ValueError as exc:
        return [("FAIL", f"globe.json: invalid JSON ({exc})")]
    lines = []
    if doc.get("scope") != "world" or doc.get("version") != 2:
        lines.append(("FAIL", f"globe.json: scope/version is {doc.get('scope')!r}/{doc.get('version')!r}, expected world/2"))
    g = doc.get("grid") or {}
    if not (g.get("cols", 0) > 0 and g.get("rows", 0) > 0 and g.get("radius", 0) > 0):
        return lines + [("FAIL", f"globe.json: bad grid {g}")]
    n = g["cols"] * g["rows"]
    proj = doc.get("projection") or {}
    if proj.get("kind") != "cea":
        lines.append(("FAIL", f"globe.json projection.kind is {proj.get('kind')!r}, expected cea"))
    for key, lo, hi in (("owner", -2, len(doc.get("states") or []) - 1), ("water", 0, 3), ("relief", 0, 3), ("cover", 0, 11)):
        arr = doc.get(key)
        if not isinstance(arr, list) or len(arr) != n:
            lines.append(("FAIL", f"globe.json {key}: expected {n} ints"))
            continue
        bad = next((v for v in arr if not isinstance(v, int) or v < lo or v > hi), None)
        if bad is not None:
            lines.append(("FAIL", f"globe.json {key}: value {bad!r} outside {lo}..{hi}"))
    states = doc.get("states") or []
    if len(states) < 100:
        lines.append(("FAIL", f"globe.json: only {len(states)} countries"))
    owner = doc.get("owner") or []
    water = doc.get("water") or []
    if isinstance(owner, list) and isinstance(water, list) and len(owner) == n:
        land = sum(1 for v in water if v == 0)
        ocean = sum(1 for v in water if v in (1, 2))
        owned = len({v for v in owner if isinstance(v, int) and v >= 0})
        if land < 1000 or ocean < 1000:
            lines.append(("FAIL", f"globe.json: {land} land and {ocean} ocean hexes"))
        elif owned < 100:
            lines.append(("FAIL", f"globe.json: only {owned} countries own a hex"))
        elif not any(level == "FAIL" for level, _ in lines):
            lines.append(("PASS", f"{g['cols']}×{g['rows']} hexes, {len(states)} countries, {land} land, {len(doc.get('rivers') or [])} rivers"))
    if not lines:
        lines.append(("NOTE", "globe.json present"))
    return lines
