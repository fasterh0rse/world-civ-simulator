"""World projection: equal area, round trip, antimeridian splits, and the shipped globe."""

import json
import math
import subprocess
import unittest
from pathlib import Path

from pipeline.build.world import LAND, LAKE, OCEAN
from pipeline.core.geo import (
    Albers,
    CylindricalEqualArea,
    MapProjection,
    lines_in_window,
    rings_in_window,
    world_projection,
)
from pipeline.core.hexgrid import HexGrid

GLOBE_PATH = Path(__file__).resolve().parents[1] / "web" / "data" / "globe.json"

LON0 = 0.0


class CeaTest(unittest.TestCase):
    def test_roundtrip(self):
        cea = CylindricalEqualArea(30, LON0)
        for lon, lat in ((0, 0), (-122.4, 37.8), (139.7, 35.7), (180, 0), (-180, -89), (12, 60)):
            x, y = cea(lon, lat)
            got = cea.inverse(x, y)
            # ±180 are the same meridian and both land on the west edge.
            want_lon = cea.lon0 + ((lon - cea.lon0 + 180) % 360 - 180)
            self.assertAlmostEqual(got[0], want_lon, places=6)
            self.assertAlmostEqual(got[1], lat, places=6)

    def test_equal_area(self):
        """A 1°×1° patch keeps its true area (smaller toward the poles) at every latitude."""
        from pipeline.core.geo import R_EARTH_KM

        cea = CylindricalEqualArea(30, 0)

        def projected(lon, lat):
            corners = (cea(lon, lat), cea(lon + 1, lat), cea(lon + 1, lat + 1), cea(lon, lat + 1))
            return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1])) / 2)

        def spherical(lat):
            dlon = math.radians(1)
            return R_EARTH_KM ** 2 * dlon * (math.sin(math.radians(lat + 1)) - math.sin(math.radians(lat)))

        for lat in (0, 30, 60):
            self.assertAlmostEqual(projected(10, lat), spherical(lat), places=4)

    def test_world_spans_the_globe(self):
        proj, width, height = world_projection(30, 0)
        self.assertEqual(proj.kind, "cea")
        self.assertGreater(width, 30000)
        self.assertGreater(height, 12000)
        # The cut is the left and right edge; the poles are the top and bottom.
        self.assertAlmostEqual(proj(-180, 0)[0], 0, places=4)
        self.assertAlmostEqual(proj(0, 90)[1], 0, places=4)
        self.assertAlmostEqual(proj(0, -90)[1], height, places=4)
        lon, lat = proj.inverse(width / 2, height / 2)
        self.assertAlmostEqual(lon, 0, places=6)
        self.assertAlmostEqual(lat, 0, places=6)

    def test_albers_map_projection_is_unchanged(self):
        proj = MapProjection(-10, 20, 5)
        albers = Albers()
        x, y = albers(-90, 40)
        self.assertEqual(proj(-90, 40), (x - (-10) + 5, 20 - y + 5))
        self.assertEqual(set(proj.to_dict()), {"min_x", "max_y", "margin"})

    def test_dateline_ring_splits_onto_both_edges(self):
        ring = [(170, -5), (170, 5), (-170, 5), (-170, -5), (170, -5)]
        parts = rings_in_window(ring, 0)
        self.assertEqual(len(parts), 2)
        east = [p for p in parts if min(lon for lon, _ in p) > 0]
        west = [p for p in parts if max(lon for lon, _ in p) < 0]
        self.assertEqual(len(east), 1)
        self.assertEqual(len(west), 1)
        self.assertGreaterEqual(min(lon for lon, _ in east[0]), 170)
        self.assertLessEqual(max(lon for lon, _ in west[0]), -170)

    def test_ring_that_does_not_cross_stays_whole(self):
        ring = [(2, 46), (8, 46), (8, 42), (2, 42), (2, 46)]
        parts = rings_in_window(ring, 0)
        self.assertEqual(len(parts), 1)
        self.assertEqual(len(parts[0]), 4)

    def test_dateline_line_splits(self):
        parts = lines_in_window([(170, 0), (-170, 10)], 0)
        self.assertEqual(len(parts), 2)
        flat = [lon for part in parts for lon, _ in part]
        self.assertTrue(any(lon >= 170 for lon in flat))
        self.assertTrue(any(lon <= -170 for lon in flat))

    def test_plain_line_stays_whole(self):
        parts = lines_in_window([(10, 0), (12, 1), (11, 3)], 0)
        self.assertEqual(len(parts), 1)
        self.assertEqual(len(parts[0]), 3)


class RasterTest(unittest.TestCase):
    def test_square_fills_its_cells(self):
        from pipeline.build.globe import _at, rasterize

        ring = [(0, 0), (100, 0), (100, 100), (0, 100)]
        grid, cols, rows = rasterize([(3, [ring])], 100, 100, 10)
        self.assertEqual((cols, rows), (10, 10))
        self.assertEqual(_at(grid, cols, rows, 10, 5, 5), 3)
        self.assertEqual(_at(grid, cols, rows, 10, 95, 95), 3)
        self.assertEqual(_at(grid, cols, rows, 10, -1, 5), -1)

    def test_later_polygon_overwrites(self):
        from pipeline.build.globe import _at, rasterize

        big = [(0, 0), (100, 0), (100, 100), (0, 100)]
        small = [(40, 40), (60, 40), (60, 60), (40, 60)]
        grid, cols, rows = rasterize([(1, [big]), (2, [small])], 100, 100, 10)
        self.assertEqual(_at(grid, cols, rows, 10, 5, 5), 1)
        self.assertEqual(_at(grid, cols, rows, 10, 50, 50), 2)


class ShippedGlobeTest(unittest.TestCase):
    """The built world hex file, read back through the projection it records."""

    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(GLOBE_PATH.read_text())
        p = cls.doc["projection"]
        cls.proj = MapProjection(
            p["min_x"], p["max_y"], p["margin"], kind=p["kind"], lat_s=p["lat_s"], lon0=p["lon0"],
        )
        g = cls.doc["grid"]
        cls.grid = HexGrid(g["radius"], g["cols"], g["rows"])

    def cell(self, lon, lat):
        i = self.grid.cell_at(*self.proj(lon, lat))
        self.assertGreaterEqual(i, 0, f"({lon}, {lat}) is outside the grid")
        return i

    def assert_country(self, lon, lat, fragment):
        i = self.cell(lon, lat)
        owner = self.doc["owner"][i]
        self.assertGreaterEqual(owner, 0, f"({lon}, {lat}) is not owned land")
        self.assertEqual(self.doc["water"][i], LAND, f"({lon}, {lat}) is not land")
        self.assertIn(fragment, self.doc["states"][owner]["name"])
        return i

    def test_scope_shape_and_majority_ocean(self):
        doc, grid = self.doc, self.grid
        self.assertEqual(doc["scope"], "world")
        self.assertEqual(doc["projection"]["kind"], "cea")
        n = grid.cols * grid.rows
        self.assertEqual(grid.size, n)
        for key in ("owner", "water", "elev", "relief", "cover"):
            self.assertEqual(len(doc[key]), n, key)
        land = sum(v == LAND for v in doc["water"])
        ocean = sum(v == OCEAN for v in doc["water"])
        self.assertGreater(land, 10000)
        self.assertGreater(ocean, land)
        self.assertGreater(len(doc["states"]), 100)
        self.assertEqual(doc["counties"], [])

    def test_recorded_projection_spans_the_earth(self):
        # The file's own projection, not a freshly built one: cut at the sides, poles at top and bottom.
        span_x = -2 * self.proj.min_x
        span_y = 2 * self.proj.max_y
        self.assertAlmostEqual(self.proj.inverse(0, span_y / 2)[0], -180, delta=0.05)
        self.assertAlmostEqual(self.proj.inverse(span_x, span_y / 2)[0], 180, delta=0.05)
        self.assertAlmostEqual(self.proj.inverse(span_x / 2, 0)[1], 90, delta=0.05)
        self.assertAlmostEqual(self.proj.inverse(span_x / 2, span_y)[1], -90, delta=0.05)

    def test_place_samples(self):
        for lon, lat, name in (
            (-100, 40, "United States"),
            (-55, -10, "Brazil"),
            (2.5, 47, "France"),
            (105, 35, "China"),
            (134, -25, "Australia"),
        ):
            self.assert_country(lon, lat, name)

        sea = self.cell(-150, 0)
        self.assertEqual(self.doc["water"][sea], OCEAN)
        self.assertLess(self.doc["owner"][sea], 0)

        pole = self.assert_country(0, -80, "Antarctica")
        col, row = self.grid.col_row(pole)
        _, lat = self.proj.inverse(*self.grid.center(col, row))
        self.assertLess(lat, -60)

        lake = self.cell(33, -1)  # Lake Victoria
        self.assertEqual(self.doc["water"][lake], LAKE)

        names = " ".join((r.get("name") or "") for r in self.doc["rivers"]).lower()
        self.assertTrue("amazon" in names or "nile" in names)

        # Russia crosses the antimeridian, so the same country is owned land on both edges.
        east = self.assert_country(175, 66, "Russia")
        west = self.assert_country(-176, 66, "Russia")
        span_x = -2 * self.proj.min_x
        xe = self.grid.center(*self.grid.col_row(east))[0]
        xw = self.grid.center(*self.grid.col_row(west))[0]
        self.assertGreater(xe, span_x * 0.85)
        self.assertLess(xw, span_x * 0.15)


class UsDetailGateTest(unittest.TestCase):
    """US places and the zoom gate, through the shipped page module and the shipped projection."""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.doc = json.loads((root / "web/data/globe.json").read_text())
        cities = json.loads((root / "web/data/cities.json").read_text())
        p = cls.doc["projection"]
        cls.proj = MapProjection(
            p["min_x"], p["max_y"], p["margin"], kind=p["kind"], lat_s=p["lat_s"], lon0=p["lon0"],
        )
        g = cls.doc["grid"]
        cls.grid = HexGrid(g["radius"], g["cols"], g["rows"])
        names = ("New York", "Los Angeles", "Chicago")
        cls.city_xy = {}
        places = []
        for name in names:
            city = next(c for c in cities if c.get("name") == name)
            cls.city_xy[name] = (city["x"], city["y"])
            places.append({"name": name, "x": city["x"], "y": city["y"]})
        west = cls.proj.project(-124.7, 24.5)
        east = cls.proj.project(-66.9, 49.4)
        framed = abs(east[0] - west[0]) * 1.2
        interior = cls.proj.project(-100, 39)
        france = cls.proj.project(2.5, 47)
        pacific = cls.proj.project(-160, 0)
        payload = {
            "places": places,
            "pacific": {"x": pacific[0], "y": pacific[1]},
            "cameras": {
                "world": {"x": cls.doc["width"] / 2, "y": cls.doc["height"] / 2, "spanKm": cls.doc["width"]},
                "usWide": {"x": interior[0], "y": interior[1], "spanKm": cls.doc["width"]},
                "usFrame": {"x": interior[0], "y": interior[1], "spanKm": framed},
                "france": {"x": france[0], "y": france[1], "spanKm": framed},
            },
        }
        script = """
import { placeUsPoint, usDetailActive, inspectWorldPoint, US_ALBERS } from "./web/js/usDetail.js";
import { readFileSync } from "fs";
const globe = JSON.parse(readFileSync("web/data/globe.json", "utf8"));
const req = JSON.parse(readFileSync(0, "utf8"));
const cities = {};
for (const p of req.places) {
  const hit = placeUsPoint(p.x, p.y, globe);
  cities[p.name] = { x: hit.x, y: hit.y, cell: hit.cell, lon: hit.lon, lat: hit.lat, usLand: hit.usLand };
}
const pac = inspectWorldPoint(req.pacific.x, req.pacific.y, globe);
const gates = {};
for (const [k, cam] of Object.entries(req.cameras)) gates[k] = usDetailActive(cam, globe);
process.stdout.write(JSON.stringify({ cities, pacific: pac, gates, albers: US_ALBERS }));
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            input=json.dumps(payload),
            text=True,
            cwd=root,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr or proc.stdout)
        cls.out = json.loads(proc.stdout)
        a = cls.out["albers"]
        cls.us_proj = MapProjection(a["min_x"], a["max_y"], a["margin"])
        cls.usa = next(i for i, s in enumerate(cls.doc["states"]) if "united states" in (s.get("name") or "").lower())

    def test_cities_sit_on_united_states_land(self):
        hits = self.out["cities"]
        for name in ("New York", "Los Angeles", "Chicago"):
            hit = hits[name]
            lon, lat = self.us_proj.inverse(*self.city_xy[name])
            self.assertAlmostEqual(hit["lon"], lon, places=2, msg=name)
            self.assertAlmostEqual(hit["lat"], lat, places=2, msg=name)
            self.assertTrue(hit["usLand"], name)
            cell = self.grid.cell_at(hit["x"], hit["y"])
            self.assertEqual(cell, hit["cell"], name)
            self.assertEqual(self.doc["water"][cell], 0, name)
            self.assertEqual(self.doc["owner"][cell], self.usa, name)
        self.assertGreater(hits["New York"]["x"], hits["Chicago"]["x"])
        self.assertGreater(hits["Chicago"]["x"], hits["Los Angeles"]["x"])

    def test_pacific_is_not_us_land(self):
        pac = self.out["pacific"]
        self.assertFalse(pac["usLand"])
        cell = self.grid.cell_at(self.proj.project(-160, 0)[0], self.proj.project(-160, 0)[1])
        self.assertEqual(pac["cell"], cell)
        self.assertEqual(self.doc["water"][cell], OCEAN)
        self.assertLess(self.doc["owner"][cell], 0)

    def test_zoom_gate(self):
        gates = self.out["gates"]
        self.assertFalse(gates["world"])
        self.assertFalse(gates["usWide"])
        self.assertTrue(gates["usFrame"])
        self.assertFalse(gates["france"])


# Coastal and inland pairs the page has to place on that country's own land.
_PAIRS = (
    ("CHN", "Shanghai", True), ("CHN", "Chengdu", False),
    ("DEU", "Hamburg", True), ("DEU", "Munich", False),
    ("JPN", "Tokyo", True), ("JPN", "Nagano", False),
    ("GBR", "Liverpool", True), ("GBR", "Birmingham", False),
    ("ARG", "Mar del Plata", True), ("ARG", "Cordoba", False),
    ("AUS", "Melbourne", True), ("AUS", "Canberra", False),
    ("BRA", "Rio de Janeiro", True), ("BRA", "Brasilia", False),
    ("CAN", "Halifax", True), ("CAN", "Calgary", False),
    ("FRA", "Nice", True), ("FRA", "Paris", False),
    ("IND", "Chennai", True), ("IND", "Delhi", False),
    ("IDN", "Jakarta", True), ("IDN", "Bandung", False),
    ("ITA", "Naples", True), ("ITA", "Milan", False),
    ("MEX", "Acapulco", True), ("MEX", "Mexico City", False),
    ("RUS", "Krasnodar", True), ("RUS", "Moscow", False),
    ("SAU", "Jeddah", True), ("SAU", "Riyadh", False),
    ("ZAF", "Durban", True), ("ZAF", "Johannesburg", False),
    ("KOR", "Ulsan", True), ("KOR", "Seoul", False),
    ("TUR", "Istanbul", True), ("TUR", "Ankara", False),
)
_YIELD_KEYS = ("food", "production", "gold", "science", "culture")
_DETAIL_ISOS = (
    "USA", "CHN", "DEU", "JPN", "GBR",
    "ARG", "AUS", "BRA", "CAN", "FRA", "IND", "IDN", "ITA", "MEX", "RUS", "SAU", "ZAF", "KOR", "TUR",
)
# Centre on that country's own land. west/east is a reading of the country,
# not a frame of every overseas hex. Russia and France are wider than the
# detail cap once those distant hexes are included, so the window stays local.
_FRAMES = {
    "ARG": (-64.18, -31.40, -73.0, -54.0),
    "AUS": (149.13, -35.28, 113.0, 153.0),
    "BRA": (-47.92, -15.78, -73.0, -35.0),
    "CAN": (-114.08, 51.08, -140.0, -53.0),
    "FRA": (2.35, 48.86, -5.0, 8.0),
    "IND": (77.23, 28.67, 68.0, 97.0),
    "IDN": (107.57, -6.95, 95.0, 141.0),
    "ITA": (9.20, 45.47, 7.0, 18.0),
    "MEX": (-99.13, 19.44, -117.0, -87.0),
    "RUS": (37.61, 55.75, 30.0, 50.0),
    "SAU": (46.72, 24.63, 35.0, 55.0),
    "ZAF": (28.03, -26.17, 17.0, 32.0),
    "KOR": (127.00, 37.57, 126.0, 130.0),
    "TUR": (32.86, 39.93, 26.0, 44.0),
}
_PLACE_NAMES = {
    "chn": "China", "deu": "Germany", "jpn": "Japan", "gbr": "United Kingdom",
    "arg": "Argentina", "aus": "Australia", "bra": "Brazil", "can": "Canada",
    "fra": "France", "ind": "India", "idn": "Indonesia", "ita": "Italy",
    "mex": "Mexico", "rus": "Russia", "sau": "Saudi Arabia", "zaf": "South Africa",
    "kor": "South Korea", "tur": "Turkey",
}


class EconomiesDetailTest(unittest.TestCase):
    """G20 countries that are one country, through the shipped placement module."""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.doc = json.loads((root / "web/data/globe.json").read_text())
        cls.us_nation = json.loads((root / "web/data/nation.json").read_text())
        p = cls.doc["projection"]
        cls.proj = MapProjection(
            p["min_x"], p["max_y"], p["margin"], kind=p["kind"], lat_s=p["lat_s"], lon0=p["lon0"],
        )
        g = cls.doc["grid"]
        cls.grid = HexGrid(g["radius"], g["cols"], g["rows"])
        cls.abbr = [str(s.get("abbr") or "").upper() for s in cls.doc["states"]]
        places = []
        for iso, name, coastal in _PAIRS:
            cities = json.loads((root / "web/data/countries" / iso.lower() / "cities.json").read_text())
            city = next(c for c in cities if c.get("name") == name)
            places.append({
                "iso": iso, "name": name, "lon": city["lon"], "lat": city["lat"],
                "coastal": city.get("coastal", coastal),
            })
        us_cities = json.loads((root / "web/data/cities.json").read_text())
        us_places = []
        for name in ("New York", "Los Angeles", "Chicago"):
            city = next(c for c in us_cities if c.get("name") == name)
            us_places.append({"name": name, "x": city["x"], "y": city["y"]})

        def cam(lon, lat, span):
            x, y = cls.proj.project(lon, lat)
            return {"x": x, "y": y, "spanKm": span}

        us_span = abs(cls.proj.project(-66.9, 49.4)[0] - cls.proj.project(-124.7, 24.5)[0]) * 1.2
        chn_span = abs(cls.proj.project(135, 35)[0] - cls.proj.project(73, 35)[0]) * 1.2
        deu_span = abs(cls.proj.project(15, 51)[0] - cls.proj.project(6, 51)[0]) * 1.2
        jpn_span = abs(cls.proj.project(145, 36)[0] - cls.proj.project(130, 36)[0]) * 1.2
        gbr_span = abs(cls.proj.project(1.5, 53)[0] - cls.proj.project(-6, 53)[0]) * 1.2
        cameras = {
            "world": {"x": cls.doc["width"] / 2, "y": cls.doc["height"] / 2, "spanKm": cls.doc["width"]},
            "usWide": cam(-100, 39, cls.doc["width"]),
            "USA": cam(-100, 39, us_span),
            "CHN": cam(104, 35, chn_span),
            "DEU": cam(10.5, 51, deu_span),
            "JPN": cam(138, 36, jpn_span),
            "GBR": cam(-2, 53, gbr_span),
            # Spain is not a G20 member. A view of its own land stays an outline.
            "spain": cam(-3.7, 40.4, us_span),
            "spainChina": cam(-3.7, 40.4, chn_span),
        }
        for iso, (lon, lat, west, east) in _FRAMES.items():
            span = abs(cls.proj.project(east, lat)[0] - cls.proj.project(west, lat)[0]) * 1.2
            cameras[iso] = cam(lon, lat, min(span, 10000))
        pacific = cls.proj.project(-160, 0)
        payload = {
            "places": places,
            "usPlaces": us_places,
            "pacific": {"x": pacific[0], "y": pacific[1]},
            "cameras": cameras,
        }
        script = """
import { placeCountryPoint, placeUsPoint, detailActive, inspectWorldPoint } from "./web/js/usDetail.js";
import { readFileSync } from "fs";
const globe = JSON.parse(readFileSync("web/data/globe.json", "utf8"));
const req = JSON.parse(readFileSync(0, "utf8"));
const placed = req.places.map((p) => {
  const hit = placeCountryPoint(p.lon, p.lat, p.iso, globe, { coastal: p.coastal });
  return { name: p.name, iso: p.iso, ...hit };
});
const us = {};
for (const p of req.usPlaces) {
  const hit = placeUsPoint(p.x, p.y, globe);
  us[p.name] = hit;
}
const pac = inspectWorldPoint(req.pacific.x, req.pacific.y, globe);
const gates = {};
for (const [k, cam] of Object.entries(req.cameras)) gates[k] = detailActive(cam, globe);
process.stdout.write(JSON.stringify({ placed, us, pacific: pac, gates }));
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            input=json.dumps(payload),
            text=True,
            cwd=root,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr or proc.stdout)
        cls.out = json.loads(proc.stdout)

    def _owner(self, cell):
        if self.doc["water"][cell]:
            return None
        idx = self.doc["owner"][cell]
        if idx < 0:
            return None
        return self.abbr[idx]

    def _water_neighbour(self, cell):
        return any(self.doc["water"][j] for j in self.grid.neighbours(cell) if j >= 0)

    def test_required_cities_sit_on_their_country(self):
        by_name = {p["name"]: p for p in self.out["placed"]}
        for iso, name, coastal in _PAIRS:
            hit = by_name[name]
            self.assertTrue(hit["onLand"], name)
            cell = self.grid.cell_at(hit["x"], hit["y"])
            self.assertEqual(cell, hit["cell"], name)
            self.assertEqual(self._owner(cell), iso, name)
            self.assertEqual(self._water_neighbour(cell), coastal, name)

    def test_us_cities_and_pacific(self):
        usa = "USA"
        for name in ("New York", "Los Angeles", "Chicago"):
            hit = self.out["us"][name]
            self.assertTrue(hit["usLand"], name)
            cell = self.grid.cell_at(hit["x"], hit["y"])
            self.assertEqual(cell, hit["cell"], name)
            self.assertEqual(self._owner(cell), usa, name)
        pac = self.out["pacific"]
        self.assertFalse(pac["usLand"])
        self.assertNotEqual(self._owner(pac["cell"]), "USA")

    def test_zoom_gate_one_country_at_a_time(self):
        gates = self.out["gates"]
        self.assertIsNone(gates["world"])
        self.assertIsNone(gates["usWide"])
        for iso in _DETAIL_ISOS:
            self.assertEqual(gates[iso], iso, iso)
        self.assertIsNone(gates["spain"])
        self.assertIsNone(gates["spainChina"])

    def test_shipped_detail_reads_that_countrys_statistics(self):
        root = Path(__file__).resolve().parents[1]
        us_yields = self.us_nation["nation"]["yields"]
        seen = {tuple(us_yields[k] for k in _YIELD_KEYS): "USA"}
        for iso in [code.lower() for code in _DETAIL_ISOS if code != "USA"]:
            base = root / "web/data/countries" / iso
            cities = json.loads((base / "cities.json").read_text())
            states = json.loads((base / "states.json").read_text())
            nation = json.loads((base / "nation.json").read_text())
            lenses = json.loads((base / "lenses.json").read_text())
            resources = json.loads((base / "resources.json").read_text())
            infra = json.loads((base / "infrastructure.json").read_text())
            military = json.loads((base / "military.json").read_text())
            wonders = json.loads((base / "wonders.json").read_text())
            trade = json.loads((base / "trade.json").read_text())
            self.assertTrue(cities, iso)
            self.assertTrue(states, iso)
            self.assertNotEqual(nation.get("scope"), "world", iso)
            place = _PLACE_NAMES[iso]
            self.assertEqual(nation.get("place_name"), place, iso)
            self.assertEqual(nation["nation"].get("name"), place, iso)
            self.assertIn(place, nation.get("population_note") or "", iso)
            self.assertIn(place, nation.get("unemployment_note") or "", iso)
            foot = (nation.get("panel_foot") or "").lower()
            for word in ("fips", "acs", "bea", "qcew", "faf5", "religion", "fema"):
                self.assertIn(word, foot, f"{iso} {word}")
            self.assertIsNotNone(nation["nation"].get("population"), iso)
            self.assertIsNotNone(nation["nation"].get("unemployment"), iso)
            self.assertEqual([y["key"] for y in nation["yields"]], list(_YIELD_KEYS), iso)
            got = nation["nation"]["yields"]
            for key in _YIELD_KEYS:
                self.assertIn(key, got, iso)
                self.assertIsNotNone(got[key], f"{iso} {key}")
                self.assertNotEqual(got[key], us_yields[key], f"{iso} {key}")
            sig = tuple(got[k] for k in _YIELD_KEYS)
            self.assertNotIn(sig, seen, f"{iso} repeats {seen.get(sig)}")
            seen[sig] = iso.upper()
            self.assertGreaterEqual(len(lenses.get("lenses") or []), 1, iso)
            self.assertTrue(resources.get("items"), iso)
            self.assertTrue(infra.get("roads"), iso)
            self.assertTrue(infra.get("rail"), iso)
            self.assertTrue(infra.get("ports"), iso)
            self.assertTrue(infra.get("airports"), iso)
            self.assertTrue(military.get("installations"), iso)
            self.assertTrue(wonders.get("wonders"), iso)
            self.assertTrue(trade.get("routes"), iso)


class MemoryAndFeedTest(unittest.TestCase):
    """Compact world columns, one decoded country, and the shared feed shape."""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.doc = json.loads((root / "web" / "data" / "globe.json").read_text())
        cls.us_nation = json.loads((root / "web" / "data" / "nation.json").read_text())
        script = r"""
import { readFileSync } from "fs";
import { decodeWorldGrid, installWorldGrid } from "./web/js/gridCodec.js";
import { prepareWorld } from "./web/js/world.js";
import { createDetailSession, snapshotDetail } from "./web/js/detailRetain.js";
import { lonLatToWorld } from "./web/js/usDetail.js";
import { normalize, readCitiesForSearch, FUNCTIONALITIES } from "./web/js/feed.js";

const read = (p) => JSON.parse(readFileSync(p, "utf8"));
const globe = read("web/data/globe.json");
const decoded = decodeWorldGrid(globe);
const usa = globe.states.findIndex((s) => s.abbr === "USA");
const chn = globe.states.findIndex((s) => s.abbr === "CHN");
let usCell = -1, cnCell = -1, ocean = -1;
for (let i = 0; i < decoded.n; i++) {
  if (usCell < 0 && globe.owner[i] === usa && globe.water[i] === 0) usCell = i;
  if (cnCell < 0 && globe.owner[i] === chn && globe.water[i] === 0) cnCell = i;
  if (ocean < 0 && globe.water[i] === 1) ocean = i;
}
const proj = globe.projection;
const at = (lon, lat) => lonLatToWorld(lon, lat, proj);
const cam = (lon, lat, span) => ({ x: at(lon, lat).x, y: at(lon, lat).y, spanKm: span });
const usSpan = Math.abs(at(-66.9, 49.4).x - at(-124.7, 24.5).x) * 1.2;
const chnSpan = Math.abs(at(135, 35).x - at(73, 35).x) * 1.2;
const deuSpan = Math.abs(at(15, 51).x - at(6, 51).x) * 1.2;
const jpnSpan = Math.abs(at(145, 36).x - at(130, 36).x) * 1.2;
const gbrSpan = Math.abs(at(1.5, 53).x - at(-6, 53).x) * 1.2;
const cameras = {
  world: { x: globe.width / 2, y: globe.height / 2, spanKm: globe.width },
  spain: cam(-3.7, 40.4, usSpan),
  USA: cam(-100, 39, usSpan),
  CHN: cam(104, 35, chnSpan),
  DEU: cam(10.5, 51, deuSpan),
  JPN: cam(138, 36, jpnSpan),
  GBR: cam(-2, 53, gbrSpan),
};
const calls = [];
const session = createDetailSession({
  async load(iso, name) {
    calls.push(`${iso}:${name}`);
    if (name === "cities") return [{ id: iso + "-1", name: iso + " City", population: 10, lon: 0, lat: 0 }];
    if (name === "nation") return { nation: { yields: { food: 1, production: 1, gold: 2, science: 3, culture: 4 } } };
    if (name === "infrastructure") return { roads: [[0, 1, 0]], rail: [[0, 1, 0]], ports: [{ name: "P", lon: 0, lat: 0 }], airports: [{ name: "A", lon: 1, lat: 1 }] };
    if (name === "military") return { installations: [{ name: "Base" }] };
    if (name === "wonders") return { wonders: [{ name: "Site" }] };
    if (name === "trade") return { routes: [{ a: "A", b: "B", value_musd: 1 }] };
    if (name === "lenses") return { lenses: [{ id: "density", name: "Density" }] };
    return null;
  },
  decode: (_iso, raw) => snapshotDetail(raw),
});
const gates = {};
for (const key of ["world", "spain"]) {
  gates[key] = await session.sync(cameras[key], globe);
}
const opened = {};
for (const iso of ["USA", "CHN", "DEU", "JPN", "GBR"]) {
  const live = await session.sync(cameras[iso], globe);
  opened[iso] = live && {
    iso: live.iso,
    cities: (live.cities || []).map((c) => c.name),
    lensColumns: live.lensColumns,
    roads: live.layers?.roads ?? null,
  };
}
const afterChina = opened.CHN;
const chinaTransfers = calls.length;
await session.sync(cameras.world, globe);
const afterLeave = session.live();
const beforeReturn = calls.length;
await session.sync(cameras.CHN, globe);
const returned = session.live();
const afterReturn = calls.length;

const usNation = read("web/data/nation.json");
const usCities = read("web/data/cities.json");
const chnCities = read("web/data/countries/chn/cities.json");
const files = {
  USA: {
    cities: usCities,
    regions: read("web/data/states.json"),
    yields: usNation,
    lenses: read("web/data/lenses.json"),
    resources: read("web/data/resources.json"),
    roads: read("web/data/infrastructure.json"),
    railroads: read("web/data/infrastructure.json"),
    ports: read("web/data/infrastructure.json"),
    military: read("web/data/military.json"),
    wonders: read("web/data/wonders.json"),
    trade: read("web/data/trade.json"),
  },
  CHN: {
    cities: chnCities,
    regions: read("web/data/countries/chn/states.json"),
    yields: read("web/data/countries/chn/nation.json"),
    lenses: read("web/data/countries/chn/lenses.json"),
    resources: read("web/data/countries/chn/resources.json"),
    roads: read("web/data/countries/chn/infrastructure.json"),
    railroads: read("web/data/countries/chn/infrastructure.json"),
    ports: read("web/data/countries/chn/infrastructure.json"),
    military: read("web/data/countries/chn/military.json"),
    wonders: read("web/data/countries/chn/wonders.json"),
    trade: read("web/data/countries/chn/trade.json"),
  },
};
const shared = {};
for (const iso of ["USA", "CHN"]) {
  shared[iso] = {};
  for (const fn of FUNCTIONALITIES) {
    const out = normalize(fn, files[iso][fn]);
    shared[iso][fn] = out.ok ? { ok: true, sample: Array.isArray(out.records) ? out.records[0] : out.records } : out;
  }
}
const valid = {
  cities: { functionality: "cities", records: [{ id: "s", name: "Sentinel Harbor", population: 424242, lon: 121.47, lat: 31.23 }] },
  regions: { functionality: "regions", records: [{ name: "Example", abbr: "EX" }] },
  yields: { functionality: "yields", records: { food: 1, production: 1, gold: 1, science: 1, culture: 1 } },
  lenses: { functionality: "lenses", records: [{ id: "density", name: "Density" }] },
  resources: { functionality: "resources", records: [{ name: "Plant", type: "coal", value: 10 }] },
  roads: { functionality: "roads", records: [{ cls: 1, pts: [[0, 0], [1, 1]] }] },
  railroads: { functionality: "railroads", records: [{ cls: 1, pts: [[0, 0], [1, 1]] }] },
  ports: { functionality: "ports", records: { ports: [{ name: "Port", lon: 0, lat: 0 }], airports: [{ name: "Air", lon: 1, lat: 1 }] } },
  military: { functionality: "military", records: [{ name: "Base" }] },
  wonders: { functionality: "wonders", records: [{ name: "Site" }] },
  trade: { functionality: "trade", records: [{ a: "A", b: "B", value_musd: 1 }] },
};
const broken = {
  cities: { functionality: "cities", records: [{ population: 1 }] },
  regions: { functionality: "regions", records: [{ abbr: "EX" }] },
  yields: { functionality: "yields", records: { food: 1 } },
  lenses: { functionality: "lenses", records: [{ id: "density" }] },
  resources: { functionality: "resources", records: [{ name: "Plant" }] },
  roads: { functionality: "roads", records: [{ pts: "nope" }] },
  railroads: { functionality: "railroads", records: [{}] },
  ports: { functionality: "ports", records: { ports: [{ lon: 1 }] } },
  military: { functionality: "military", records: [{ component: "navy" }] },
  wonders: { functionality: "wonders", records: [{ kind: "site" }] },
  trade: { functionality: "trade", records: [{ value_musd: 1 }] },
};
const accepted = {};
const rejected = {};
for (const fn of FUNCTIONALITIES) {
  accepted[fn] = normalize(fn, valid[fn]);
  rejected[fn] = normalize(fn, broken[fn]);
}
const sentinel = readCitiesForSearch(accepted.cities.records)[0];
const omitted = normalize("cities", null);
const installed = read("web/data/globe.json");
installWorldGrid(installed);
const prepared = prepareWorld(installed, [], {});
const preparedCheck = {
  version: prepared.version,
  sameWater: prepared.water === installed.water,
  oceanWater: prepared.water[ocean],
  chinaCover: prepared.cover[cnCell],
  usRelief: prepared.relief[usCell],
};
process.stdout.write(JSON.stringify({
  n: decoded.n,
  residentBytes: decoded.residentBytes,
  samples: { us: usCell, china: cnCell, ocean },
  cells: { us: decoded.cell(usCell), china: decoded.cell(cnCell), ocean: decoded.cell(ocean) },
  gates, opened, afterChina, afterLeave, returned: returned && returned.iso,
  chinaTransfers, beforeReturn, afterReturn,
  shared,
  accepted: Object.fromEntries(FUNCTIONALITIES.map((fn) => [fn, { ok: accepted[fn].ok, reason: accepted[fn].reason || "" }])),
  rejected: Object.fromEntries(FUNCTIONALITIES.map((fn) => [fn, { ok: rejected[fn].ok, reason: rejected[fn].reason || "" }])),
  sentinel,
  omitted: omitted.records,
  gold: shared.USA.yields.ok ? shared.USA.yields.sample.gold : null,
  prepared: preparedCheck,
}));
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            text=True,
            cwd=root,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr or proc.stdout)
        cls.out = json.loads(proc.stdout)

    def test_columns_are_compact_and_match_the_globe(self):
        n = self.out["n"]
        self.assertEqual(n, self.doc["grid"]["cols"] * self.doc["grid"]["rows"])
        self.assertLessEqual(self.out["residentBytes"], n * 8 * 5 / 2)
        self.assertGreater(self.out["residentBytes"], 0)
        for key, field in (("us", "us"), ("china", "china"), ("ocean", "ocean")):
            idx = self.out["samples"][key]
            self.assertGreaterEqual(idx, 0, key)
            got = self.out["cells"][key]
            self.assertEqual(got["owner"], self.doc["owner"][idx], key)
            self.assertEqual(got["elevation"], self.doc["elev"][idx], key)
            self.assertEqual(got["water"], self.doc["water"][idx], key)
            self.assertEqual(got["relief"], self.doc["relief"][idx], key)
            self.assertEqual(got["cover"], self.doc["cover"][idx], key)
        self.assertEqual(self.doc["water"][self.out["samples"]["us"]], 0)
        self.assertEqual(self.doc["water"][self.out["samples"]["china"]], 0)
        self.assertEqual(self.doc["water"][self.out["samples"]["ocean"]], 1)
        prepared = self.out["prepared"]
        china = self.out["samples"]["china"]
        us = self.out["samples"]["us"]
        self.assertEqual(prepared["version"], 2)
        self.assertTrue(prepared["sameWater"])
        self.assertEqual(prepared["oceanWater"], self.doc["water"][self.out["samples"]["ocean"]])
        self.assertEqual(prepared["chinaCover"], self.doc["cover"][china])
        self.assertEqual(prepared["usRelief"], self.doc["relief"][us])

    def test_one_country_is_decoded_and_then_dropped(self):
        self.assertIsNone(self.out["gates"]["world"])
        self.assertIsNone(self.out["gates"]["spain"])
        for iso in ("USA", "CHN", "DEU", "JPN", "GBR"):
            live = self.out["opened"][iso]
            self.assertEqual(live["iso"], iso)
            self.assertTrue(live["cities"])
            self.assertIsNone(live["lensColumns"])
            self.assertTrue(live["roads"])
        self.assertIsNone(self.out["afterLeave"])
        self.assertEqual(self.out["returned"], "CHN")
        self.assertEqual(self.out["beforeReturn"], self.out["chinaTransfers"])
        self.assertEqual(self.out["afterReturn"], self.out["chinaTransfers"])
        self.assertGreater(self.out["chinaTransfers"], 0)

    def test_shared_shape_accepts_shipped_files_and_refuses_a_broken_feed(self):
        us_gold = self.us_nation["nation"]["yields"]["gold"]
        self.assertEqual(self.out["gold"], us_gold)
        self.assertIsNone(self.out["omitted"])
        for iso in ("USA", "CHN"):
            city = self.out["shared"][iso]["cities"]["sample"]
            for key in ("name", "population", "lon", "lat", "x", "y", "yields", "median_income"):
                self.assertIn(key, city, f"{iso} {key}")
            yields = self.out["shared"][iso]["yields"]["sample"]
            self.assertEqual(list(yields), ["food", "production", "gold", "science", "culture"])
            for fn in ("regions", "lenses", "resources", "roads", "railroads", "ports", "military", "wonders", "trade"):
                self.assertTrue(self.out["shared"][iso][fn]["ok"], f"{iso} {fn}")
        self.assertIsNone(self.out["shared"]["CHN"]["cities"]["sample"]["median_income"])
        for fn, row in self.out["accepted"].items():
            self.assertTrue(row["ok"], fn)
        for fn, row in self.out["rejected"].items():
            self.assertFalse(row["ok"], fn)
            self.assertTrue(row["reason"], fn)
        sent = self.out["sentinel"]
        self.assertEqual(sent["name"], "Sentinel Harbor")
        self.assertEqual(sent["population"], 424242)
        self.assertIsNone(sent["median_income"])
        self.assertNotEqual(sent["population"], self.us_nation["nation"]["population"])


if __name__ == "__main__":
    unittest.main()
