"""Small, dependency-free geometry helpers.

Everything on the map lives in "map km", shifted so the top-left of the map is
(0, 0) and y points *down* (like screen coordinates). The United States map uses
an Albers equal-area conic. The world map uses a cylindrical equal-area
projection (a cut globe: the antimeridian is the left and right edge). Both the
hex grid and the browser use this space.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from typing import IO, Iterable, Iterator

R_EARTH_KM = 6371.0088


class Albers:
    """Albers equal-area conic, standard USGS parameters for the lower 48."""

    def __init__(self, lat1=29.5, lat2=45.5, lat0=37.5, lon0=-96.0):
        p1, p2, p0 = map(math.radians, (lat1, lat2, lat0))
        self.lon0 = math.radians(lon0)
        self.n = (math.sin(p1) + math.sin(p2)) / 2
        self.c = math.cos(p1) ** 2 + 2 * self.n * math.sin(p1)
        self.rho0 = R_EARTH_KM * math.sqrt(self.c - 2 * self.n * math.sin(p0)) / self.n

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        rho = R_EARTH_KM * math.sqrt(self.c - 2 * self.n * math.sin(math.radians(lat))) / self.n
        theta = self.n * (math.radians(lon) - self.lon0)
        return rho * math.sin(theta), self.rho0 - rho * math.cos(theta)

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """Albers km → (lon, lat)."""
        dy = self.rho0 - y
        rho = math.hypot(x, dy)
        theta = math.atan2(x, dy)
        s = (self.c - (rho * self.n / R_EARTH_KM) ** 2) / (2 * self.n)
        return math.degrees(self.lon0 + theta / self.n), math.degrees(math.asin(max(-1.0, min(1.0, s))))


class CylindricalEqualArea:
    """Lambert cylindrical equal-area. `lat_s` is the standard parallel (degrees).

    x = R · Δλ · cos(lat_s),  y = R · sin(lat) / cos(lat_s), y north, kilometres.
    A degree of longitude is the same width everywhere, so a rectangular hex grid
    covers the globe and every hex has the same area. `lon0` is the central
    meridian; the cut (the map's left and right edge) is lon0 ± 180°.
    """

    def __init__(self, lat_s: float = 30.0, lon0: float = 0.0):
        self.lat_s = lat_s
        self.lon0 = lon0
        self.cos_s = math.cos(math.radians(lat_s))
        self.half_w = math.pi * R_EARTH_KM * self.cos_s
        self.half_h = R_EARTH_KM / self.cos_s

    def __call__(self, lon: float, lat: float, wrap: bool = True) -> tuple[float, float]:
        dlon = lon - self.lon0
        if wrap:
            dlon = (dlon + 180.0) % 360.0 - 180.0
        lat = max(-90.0, min(90.0, lat))
        x = R_EARTH_KM * math.radians(dlon) * self.cos_s
        y = R_EARTH_KM * math.sin(math.radians(lat)) / self.cos_s
        return x, y

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """Projection km (y north) → (lon, lat). Lon is unwrapped (may pass ±180)."""
        dlon = x / (R_EARTH_KM * self.cos_s)
        s = (y * self.cos_s) / R_EARTH_KM
        return self.lon0 + math.degrees(dlon), math.degrees(math.asin(max(-1.0, min(1.0, s))))


class AlbersEllipsoid:
    """Ellipsoidal Albers equal-area (Snyder 1987, eqs. 14-3..14-6), output in metres.

    Defaults are EPSG:5070 (NAD83 / Conus Albers): GRS80, lat0 23, lon0 -96,
    standard parallels 29.5 and 45.5. Used to look up rasters such as NLCD.
    """

    def __init__(self, lat1=29.5, lat2=45.5, lat0=23.0, lon0=-96.0, a=6378137.0, inv_f=298.257222101):
        f = 1 / inv_f
        self.a = a
        self.e2 = f * (2 - f)
        self.e = math.sqrt(self.e2)
        self.lon0 = math.radians(lon0)
        p1, p2, p0 = map(math.radians, (lat1, lat2, lat0))
        m1, m2 = self._m(p1), self._m(p2)
        q1, q2, q0 = self._q(p1), self._q(p2), self._q(p0)
        self.n = (m1 * m1 - m2 * m2) / (q2 - q1)
        self.c = m1 * m1 + self.n * q1
        self.rho0 = a * math.sqrt(self.c - self.n * q0) / self.n

    def _m(self, phi: float) -> float:
        s = math.sin(phi)
        return math.cos(phi) / math.sqrt(1 - self.e2 * s * s)

    def _q(self, phi: float) -> float:
        s, e = math.sin(phi), self.e
        return (1 - self.e2) * (s / (1 - self.e2 * s * s) - math.log((1 - e * s) / (1 + e * s)) / (2 * e))

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        rho = self.a * math.sqrt(self.c - self.n * self._q(math.radians(lat))) / self.n
        theta = self.n * (math.radians(lon) - self.lon0)
        return rho * math.sin(theta), self.rho0 - rho * math.cos(theta)


@dataclass
class MapProjection:
    """lon/lat → map km (origin top-left, y down).

    `kind="albers"` (the default) is the contiguous-US conic. `kind="cea"` is the
    world cylindrical equal-area; `lat_s` and `lon0` are its parameters. Existing
    callers pass (min_x, max_y, margin) and stay on Albers.
    """

    min_x: float
    max_y: float
    margin: float
    kind: str = "albers"
    lat_s: float = 30.0
    lon0: float = 0.0

    def __post_init__(self):
        if self.kind == "cea":
            self._proj = CylindricalEqualArea(self.lat_s, self.lon0)
        elif self.kind == "albers":
            self._proj = self._albers = Albers()
        else:
            raise ValueError(f"unknown projection kind {self.kind!r}")

    def project(self, lon: float, lat: float, *, wrap: bool = True) -> tuple[float, float]:
        """lon/lat → map km. `wrap=False` keeps a longitude that was already placed in the CEA window."""
        if isinstance(self._proj, CylindricalEqualArea):
            x, y = self._proj(lon, lat, wrap=wrap)
        else:
            x, y = self._proj(lon, lat)
        return x - self.min_x + self.margin, self.max_y - y + self.margin

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        return self.project(lon, lat, wrap=True)

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """map km → (lon, lat)."""
        return self._proj.inverse(x + self.min_x - self.margin, self.max_y + self.margin - y)

    def to_dict(self) -> dict:
        out = {"min_x": self.min_x, "max_y": self.max_y, "margin": self.margin}
        if self.kind != "albers":
            out.update(kind=self.kind, lat_s=self.lat_s, lon0=self.lon0)
        return out


def world_projection(lat_s: float = 30.0, lon0: float = 0.0) -> tuple[MapProjection, float, float]:
    """A CEA map of the whole globe: (projection, width_km, height_km). Margin is 0; the edges are the cut."""
    cea = CylindricalEqualArea(lat_s, lon0)
    proj = MapProjection(-cea.half_w, cea.half_h, 0.0, kind="cea", lat_s=lat_s, lon0=lon0)
    return proj, 2 * cea.half_w, 2 * cea.half_h


def unwrap_longitudes(line: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Make longitudes continuous: each step stays within 180° of the previous point."""
    if not line:
        return []
    lon0, lat0 = line[0]
    out = [(lon0, lat0)]
    prev = lon0
    for lon, lat in line[1:]:
        while lon - prev > 180.0:
            lon -= 360.0
        while prev - lon > 180.0:
            lon += 360.0
        out.append((lon, lat))
        prev = lon
    return out


def _open_ring(ring: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(ring) >= 2 and ring[0] == ring[-1]:
        return ring[:-1]
    return list(ring)


def _clip_halfplane(ring, inside, cross):
    """Sutherland–Hodgman clip of a closed ring to one half-plane."""
    if not ring:
        return []
    out = []
    prev = ring[-1]
    prev_in = inside(prev)
    for cur in ring:
        cur_in = inside(cur)
        if cur_in:
            if not prev_in:
                out.append(cross(prev, cur))
            out.append(cur)
        elif prev_in:
            out.append(cross(prev, cur))
        prev, prev_in = cur, cur_in
    return out


def _cross_lon(a, b, lon: float) -> tuple[float, float]:
    dx = b[0] - a[0]
    if dx == 0:
        return (lon, a[1])
    t = (lon - a[0]) / dx
    return (lon, a[1] + t * (b[1] - a[1]))


def _dedupe(ring: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for p in ring:
        if not out or abs(p[0] - out[-1][0]) > 1e-9 or abs(p[1] - out[-1][1]) > 1e-9:
            out.append(p)
    if len(out) >= 2 and abs(out[0][0] - out[-1][0]) < 1e-9 and abs(out[0][1] - out[-1][1]) < 1e-9:
        out.pop()
    return out


def rings_in_window(ring: list[tuple[float, float]], lon0: float = 0.0) -> list[list[tuple[float, float]]]:
    """Split a lon/lat ring into pieces that each lie in (lon0−180, lon0+180].

    A polygon that crosses the antimeridian comes back as one piece on each side of
    the cut, so it can be projected without a jump across the whole map.
    """
    pts = _open_ring(unwrap_longitudes(ring))
    if len(pts) < 3:
        return []
    west, east = lon0 - 180.0, lon0 + 180.0
    lons = [p[0] for p in pts]
    k_min = math.floor((min(lons) - west) / 360.0)
    k_max = math.floor((max(lons) - 1e-9 - west) / 360.0)
    out = []
    for k in range(k_min, k_max + 1):
        lo, hi = west + 360.0 * k, east + 360.0 * k
        clipped = _clip_halfplane(pts, lambda p, lo=lo: p[0] >= lo - 1e-9, lambda a, b, lo=lo: _cross_lon(a, b, lo))
        clipped = _clip_halfplane(clipped, lambda p, hi=hi: p[0] <= hi + 1e-9, lambda a, b, hi=hi: _cross_lon(a, b, hi))
        clipped = _dedupe(clipped)
        if len(clipped) >= 3:
            out.append([(lon - 360.0 * k, lat) for lon, lat in clipped])
    return out


def lines_in_window(line: list[tuple[float, float]], lon0: float = 0.0) -> list[list[tuple[float, float]]]:
    """Split a lon/lat polyline into pieces that each lie in (lon0−180, lon0+180]."""
    pts = unwrap_longitudes(line)
    if len(pts) < 2:
        return []
    west = lon0 - 180.0
    bands: list[list[tuple[float, float]]] = []
    cur = [pts[0]]
    band = math.floor((pts[0][0] - west) / 360.0)

    def flush():
        if len(cur) >= 2:
            bands.append(list(cur))

    for b in pts[1:]:
        a = cur[-1]
        b_band = math.floor((b[0] - west) / 360.0)
        if b_band == band:
            cur.append(b)
            continue
        direction = 1 if b[0] > a[0] else -1
        lon_a, lat_a = a
        while math.floor((lon_a - west) / 360.0) != b_band:
            band_now = math.floor((lon_a - west) / 360.0)
            boundary = west + 360.0 * (band_now + 1 if direction > 0 else band_now)
            t = (boundary - a[0]) / (b[0] - a[0])
            plat = a[1] + t * (b[1] - a[1])
            cur.append((boundary, plat))
            flush()
            lon_a = boundary
            cur = [(boundary, plat)]
            band = math.floor((boundary + direction * 1e-6 - west) / 360.0)
        cur.append(b)
        band = b_band
    flush()
    pieces = []
    for buf in bands:
        mean = sum(p[0] for p in buf) / len(buf)
        k = math.floor((mean - west) / 360.0)
        folded = [(lon - 360.0 * k, lat) for lon, lat in buf]
        if len(folded) >= 2:
            pieces.append(folded)
    return pieces


def ring_contains(ring: list[tuple[float, float]], x: float, y: float) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


class Shape:
    """A (multi)polygon as a bag of rings; even-odd rule handles holes."""

    def __init__(self, rings: Iterable[list[tuple[float, float]]]):
        self.rings = [r for r in rings if len(r) >= 3]
        xs = [p[0] for r in self.rings for p in r] or [0]
        ys = [p[1] for r in self.rings for p in r] or [0]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.bbox
        if x < x0 or x > x1 or y < y0 or y > y1:
            return False
        inside = False
        for r in self.rings:
            if ring_contains(r, x, y):
                inside = not inside
        return inside


class ShapeIndex:
    """Bucket shapes by coarse grid square so point lookups only test a few shapes."""

    def __init__(self, shapes: list[Shape], cell_km: float = 100.0):
        self.shapes = shapes
        self.cell = cell_km
        self.buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
        for k, s in enumerate(shapes):
            x0, y0, x1, y1 = s.bbox
            for gx in range(int(x0 // cell_km), int(x1 // cell_km) + 1):
                for gy in range(int(y0 // cell_km), int(y1 // cell_km) + 1):
                    self.buckets[(gx, gy)].append(k)

    def locate(self, x: float, y: float) -> int:
        for k in self.buckets.get((int(x // self.cell), int(y // self.cell)), ()):
            if self.shapes[k].contains(x, y):
                return k
        return -1


# --- file formats -----------------------------------------------------------

KML_NS = "{http://www.opengis.net/kml/2.2}"


def read_kml_placemarks(fileobj: IO[bytes]) -> Iterator[tuple[dict, list[list[tuple[float, float]]]]]:
    """Yield (properties, rings) for each Placemark in a Census cartographic KML."""
    for _, el in ET.iterparse(fileobj):
        if el.tag != KML_NS + "Placemark":
            continue
        props = {sd.get("name"): (sd.text or "") for sd in el.iter(KML_NS + "SimpleData")}
        rings = []
        for coords in el.iter(KML_NS + "coordinates"):
            pts = []
            for tok in (coords.text or "").split():
                lon, lat = tok.split(",")[:2]
                pts.append((round(float(lon), 5), round(float(lat), 5)))
            rings.append(pts)
        yield props, rings
        el.clear()


def geojson_rings(geom: dict) -> list[list[tuple[float, float]]]:
    t, c = geom["type"], geom["coordinates"]
    polys = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    return [[(round(x, 5), round(y, 5)) for x, y, *_ in ring] for poly in polys for ring in poly]


def geojson_lines(geom: dict) -> list[list[tuple[float, float]]]:
    t, c = geom["type"], geom["coordinates"]
    lines = [c] if t == "LineString" else c if t == "MultiLineString" else []
    return [[(round(x, 5), round(y, 5)) for x, y, *_ in line] for line in lines]


def load_geojson(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["features"]


def bbox_intersects(points: Iterable[tuple[float, float]], bbox: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = bbox
    return any(x0 <= x <= x1 and y0 <= y <= y1 for x, y in points)
