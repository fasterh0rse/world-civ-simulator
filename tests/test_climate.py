"""Globe terrain colour follows climate, not a green lowland ramp.

The page paints land with no cover survey from web/js/climate.js inside prepareWorld.
These checks call that shipped path on web/data/globe.json.
"""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ClimateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = r"""
import { prepareWorld } from "./web/js/world.js";
import { readFileSync } from "fs";
const globe = JSON.parse(readFileSync("web/data/globe.json", "utf8"));
const w = prepareWorld(globe, []);
const grid = w.grid;
const cell = (lon, lat) => {
  const p = globe.projection;
  const RAD = Math.PI / 180, RE = 6371.0088;
  const cos = Math.cos((p.lat_s ?? 30) * RAD);
  let dlon = lon - (p.lon0 ?? 0);
  dlon = ((((dlon + 180) % 360) + 360) % 360) - 180;
  const X = RE * (dlon * RAD) * cos;
  const Y = RE * Math.sin(lat * RAD) / cos;
  const x = X - p.min_x + (p.margin || 0);
  const y = p.max_y - Y + (p.margin || 0);
  let i = grid.cellAt(x, y);
  if (w.water[i]) {
    const seen = new Uint8Array(grid.size);
    let ring = [i];
    seen[i] = 1;
    for (let n = 0; n < 4 && w.water[i]; n++) {
      const next = [];
      for (const c of ring) for (let d = 0; d < 6; d++) {
        const j = grid.neighbour(c, d);
        if (j >= 0 && !seen[j]) { seen[j] = 1; next.push(j); if (!w.water[j]) i = j; }
      }
      ring = next;
    }
  }
  const rgb = w.terrainColors[i];
  return { i, water: w.water[i], cover: w.cover[i], m: w.moisture[i], r: rgb[0], g: rgb[1], b: rgb[2] };
};
const places = {
  alice: cell(133.9, -23.7),
  simpson: cell(137.5, -25.5),
  sydney: cell(151.2, -33.9),
  sahara: cell(5, 23),
  amazon: cell(-60, -3),
  antarctica: cell(80, -80),
};
console.log(JSON.stringify(places));
"""
        proc = subprocess.run(
            ["node", "--input-type=module"],
            input=script, text=True, capture_output=True, cwd=ROOT, timeout=120,
        )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr[-2000:] or proc.stdout[-2000:])
        cls.places = json.loads(proc.stdout)

    def test_australian_interior_is_not_green(self):
        for name in ("alice", "simpson"):
            p = self.places[name]
            self.assertEqual(p["water"], 0, name)
            self.assertLess(p["m"], 0.25, name)
            self.assertGreater(p["r"], p["g"] + 8, name)

    def test_rainy_places_stay_green(self):
        for name in ("sydney", "amazon"):
            p = self.places[name]
            self.assertEqual(p["water"], 0, name)
            self.assertGreater(p["m"], 0.7, name)
            self.assertGreater(p["g"], p["r"], name)

    def test_sahara_is_sand(self):
        p = self.places["sahara"]
        self.assertEqual(p["water"], 0)
        self.assertLess(p["m"], 0.2)
        self.assertGreater(p["r"], p["g"])

    def test_antarctica_stays_ice(self):
        p = self.places["antarctica"]
        self.assertEqual(p["cover"], 11)
        self.assertLess(p["m"], 0)
        self.assertGreater(p["r"], 180)
        self.assertGreater(p["g"], 180)
