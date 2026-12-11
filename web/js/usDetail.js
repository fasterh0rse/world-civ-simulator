// Where a United States place lands on the world hex map, and when the camera is
// zoomed in far enough to show that country's cities and statistics.
//
// US datasets store Albers kilometres (pipeline/core/geo.py, the shipped US grid).
// The world map is cylindrical equal-area. This module is the only copy of that
// conversion the page uses; tests import it directly. Keep the formulas in sync
// with pipeline/core/geo.py (Albers, CylindricalEqualArea, MapProjection).

import { makeGrid } from "./hex.js";

const RAD = Math.PI / 180;
const R = 6371.0088;

// USGS Albers for the lower 48, matching pipeline.core.geo.Albers.
const ALBERS = (() => {
  const p1 = 29.5 * RAD, p2 = 45.5 * RAD, p0 = 37.5 * RAD;
  const n = (Math.sin(p1) + Math.sin(p2)) / 2;
  const c = Math.cos(p1) ** 2 + 2 * n * Math.sin(p1);
  return { n, c, rho0: (R * Math.sqrt(c - 2 * n * Math.sin(p0))) / n, lon0: -96 * RAD };
})();

// data/interim projection of the shipped US grid (world.json does not inline it).
export const US_ALBERS = { min_x: -2350.109311515341, max_y: 1559.2228881834299, margin: 200 };
export const US_GRID = { radius: 25, cols: 117, rows: 90 };

// A view this wide (or wider) is the Earth, not a reading of one country.
// The lower 48 is about 5,600 km across; China framed is under 8,000 km;
// the world is about 35,000 km. One cap covers every country that has detail.
export const US_DETAIL_MAX_SPAN_KM = 11000;

// The economies whose cities and statistics load on this map. The G20 members
// that are one country. The European Union and the African Union are not.
// Anyone else, including Spain, stays a country outline.
export const DETAIL_ISOS = [
  "USA", "CHN", "DEU", "JPN", "GBR",
  "ARG", "AUS", "BRA", "CAN", "FRA", "IND", "IDN", "ITA", "MEX", "RUS", "SAU", "ZAF", "KOR", "TUR",
];

const grids = new WeakMap();

function gridOf(world) {
  let g = grids.get(world);
  if (!g) {
    g = makeGrid(world.grid);
    grids.set(world, g);
  }
  return g;
}

let usaCache = new WeakMap();
function usaIndex(world) {
  let i = usaCache.get(world);
  if (i === undefined) {
    i = (world.states || []).findIndex((s) => /united states/i.test(s?.name || ""));
    usaCache.set(world, i);
  }
  return i;
}

/** ISO3 abbreviation of the country that owns a dry-land cell, or null. */
export function ownerIso(world, cell) {
  if (cell == null || cell < 0) return null;
  if (world.water?.[cell]) return null;
  const idx = world.owner?.[cell];
  if (!(idx >= 0)) return null;
  const abbr = String(world.states?.[idx]?.abbr || "").toUpperCase();
  return abbr || null;
}

/** True when the world-map cell is dry land owned by the United States. */
export function isUnitedStatesLand(world, cell) {
  return ownerIso(world, cell) === "USA" && usaIndex(world) >= 0;
}

function waterNeighbour(world, grid, cell) {
  if (cell == null || cell < 0) return false;
  for (let d = 0; d < 6; d++) {
    const j = grid.neighbour(cell, d);
    if (j >= 0 && world.water?.[j]) return true;
  }
  return false;
}

function nearestLand(world, grid, start, x, y, maxRing, pred) {
  if (start < 0) return -1;
  const seen = new Uint8Array(grid.size);
  let frontier = [start];
  seen[start] = 1;
  for (let ring = 1; ring <= maxRing; ring++) {
    const next = [];
    let best = -1;
    let bestD = Infinity;
    for (const i of frontier) {
      for (let d = 0; d < 6; d++) {
        const j = grid.neighbour(i, d);
        if (j < 0 || seen[j]) continue;
        seen[j] = 1;
        next.push(j);
        if (!pred(j)) continue;
        const dx = grid.cx(j) - x;
        const dy = grid.cy(j) - y;
        const dist = dx * dx + dy * dy;
        if (dist < bestD) {
          bestD = dist;
          best = j;
        }
      }
    }
    if (best >= 0) return best;
    frontier = next;
    if (!frontier.length) break;
  }
  return -1;
}

/** Albers map km → lon/lat. `proj` defaults to the shipped US grid. */
export function albersToLonLat(x, y, proj = US_ALBERS) {
  const X = x + proj.min_x - proj.margin;
  const Y = proj.max_y + proj.margin - y;
  const dy = ALBERS.rho0 - Y;
  const rho = Math.hypot(X, dy);
  const s = (ALBERS.c - ((rho * ALBERS.n) / R) ** 2) / (2 * ALBERS.n);
  return {
    lon: (ALBERS.lon0 + Math.atan2(X, dy) / ALBERS.n) / RAD,
    lat: Math.asin(Math.max(-1, Math.min(1, s))) / RAD,
  };
}

/** lon/lat → Albers map km on the shipped US grid. */
export function lonLatToAlbers(lon, lat, proj = US_ALBERS) {
  const phi = Math.max(-90, Math.min(90, lat)) * RAD;
  const rho = (R * Math.sqrt(ALBERS.c - 2 * ALBERS.n * Math.sin(phi))) / ALBERS.n;
  const theta = ALBERS.n * (lon * RAD - ALBERS.lon0);
  const X = rho * Math.sin(theta);
  const Y = ALBERS.rho0 - rho * Math.cos(theta);
  return { x: X - proj.min_x + proj.margin, y: proj.max_y - Y + proj.margin };
}

/** lon/lat → world map km, using the projection recorded on globe.json. */
export function lonLatToWorld(lon, lat, projection) {
  const latS = projection.lat_s ?? 30;
  const lon0 = projection.lon0 ?? 0;
  const cos = Math.cos(latS * RAD);
  let dlon = lon - lon0;
  dlon = ((((dlon + 180) % 360) + 360) % 360) - 180;
  const X = R * (dlon * RAD) * cos;
  const Y = R * Math.sin(Math.max(-90, Math.min(90, lat)) * RAD) / cos;
  const margin = projection.margin || 0;
  return { x: X - projection.min_x + margin, y: projection.max_y - Y + margin };
}

/** World map km → lon/lat. */
export function worldToLonLat(x, y, projection) {
  const margin = projection.margin || 0;
  const X = x + projection.min_x - margin;
  const Y = projection.max_y + margin - y;
  const latS = projection.lat_s ?? 30;
  const lon0 = projection.lon0 ?? 0;
  const cos = Math.cos(latS * RAD);
  return {
    lon: lon0 + X / (R * cos) / RAD,
    lat: Math.asin(Math.max(-1, Math.min(1, (Y * cos) / R))) / RAD,
  };
}

function nearestUsLand(world, grid, start, x, y, maxRing) {
  return nearestLand(world, grid, start, x, y, maxRing, (cell) => isUnitedStatesLand(world, cell));
}

/**
 * Albers map km of a US place → world-map position.
 * Returns {x, y, cell, lon, lat, usLand, snapped}. A harbour that falls in a
 * coastal water hex is moved onto the nearest United States land hex.
 * `world` is the globe document (projection, grid, owner, water, states).
 */
export function placeUsPoint(x, y, world) {
  const grid = gridOf(world);
  const { lon, lat } = albersToLonLat(x, y);
  const wp = lonLatToWorld(lon, lat, world.projection);
  let cell = grid.cellAt(wp.x, wp.y);
  if (isUnitedStatesLand(world, cell)) {
    return { x: wp.x, y: wp.y, cell, lon, lat, usLand: true, snapped: false };
  }
  const best = nearestUsLand(world, grid, cell, wp.x, wp.y, 5);
  if (best >= 0) {
    return {
      x: grid.cx(best), y: grid.cy(best), cell: best, lon, lat, usLand: true, snapped: true,
    };
  }
  return { x: wp.x, y: wp.y, cell, lon, lat, usLand: false, snapped: false };
}

/** World-map km → {cell, usLand}, with no snapping. */
export function inspectWorldPoint(x, y, world) {
  const cell = gridOf(world).cellAt(x, y);
  return { cell, usLand: isUnitedStatesLand(world, cell) };
}

/**
 * lon/lat of a place → a world-map hex owned by `iso`.
 * `opts.coastal === true` moves the place onto the nearest coastal land hex of
 * that country (a harbour that falls in the water, or a port a short way up a
 * river). `opts.coastal === false` keeps it on an inland hex. The snap never
 * crosses into another country.
 * Returns {x, y, cell, lon, lat, iso, onLand, snapped, coastal}.
 */
export function placeCountryPoint(lon, lat, iso, world, opts = {}) {
  const grid = gridOf(world);
  const wp = lonLatToWorld(lon, lat, world.projection);
  const maxRing = opts.maxRing ?? 8;
  const start = grid.cellAt(wp.x, wp.y);
  const want = String(iso || "").toUpperCase();
  const isLand = (cell) => ownerIso(world, cell) === want;
  const coast = (cell) => isLand(cell) && waterNeighbour(world, grid, cell);
  const inland = (cell) => isLand(cell) && !waterNeighbour(world, grid, cell);
  const pack = (cell, snapped) => ({
    x: snapped ? grid.cx(cell) : wp.x,
    y: snapped ? grid.cy(cell) : wp.y,
    cell, lon, lat, iso: want, onLand: true, snapped,
    coastal: waterNeighbour(world, grid, cell),
  });
  const miss = {
    x: wp.x, y: wp.y, cell: start, lon, lat, iso: want, onLand: false, snapped: false, coastal: false,
  };
  if (opts.coastal === true) {
    if (coast(start)) return pack(start, false);
    const best = nearestLand(world, grid, start, wp.x, wp.y, maxRing, coast);
    if (best >= 0) return pack(best, true);
  } else if (opts.coastal === false) {
    if (inland(start)) return pack(start, false);
    const best = nearestLand(world, grid, start, wp.x, wp.y, maxRing, inland);
    if (best >= 0) return pack(best, true);
  }
  if (isLand(start)) return pack(start, false);
  const best = nearestLand(world, grid, start, wp.x, wp.y, maxRing, isLand);
  return best >= 0 ? pack(best, true) : miss;
}

/**
 * Which one country's detail this camera should show, or null.
 * `camera` is {x, y, spanKm}: centre in world kilometres and the width of the
 * view. The view has to be close enough to read a first-level region.
 * The centre has to be that country's own land. Water just off its coast still
 * counts. Another country's land does not, even when the border is one hex away
 * — except the United States rule below, which the original zoom gate keeps.
 */
export function detailActive(camera, world) {
  if (!(camera.spanKm > 0) || camera.spanKm > US_DETAIL_MAX_SPAN_KM) return null;
  const grid = gridOf(world);
  const cell = grid.cellAt(camera.x, camera.y);
  const here = ownerIso(world, cell);
  if (here && DETAIL_ISOS.includes(here)) return here;
  // Shipped United States rule: a hex of water, or even a neighbour's land,
  // still opens the US when a neighbouring hex is United States land.
  if (cell >= 0) {
    for (let d = 0; d < 6; d++) {
      if (isUnitedStatesLand(world, grid.neighbour(cell, d))) return "USA";
    }
  }
  // The other economies open from their own coast, not from the land next door.
  if (cell < 0 || here) return null;
  let found = null;
  for (let d = 0; d < 6; d++) {
    const iso = ownerIso(world, grid.neighbour(cell, d));
    if (!iso || !DETAIL_ISOS.includes(iso) || iso === "USA") continue;
    if (found && found !== iso) return null;
    found = iso;
  }
  return found;
}

/**
 * Whether US cities, yields and lenses should be on screen.
 * True only for the United States branch of detailActive, so the original
 * zoom tests keep the same answers.
 */
export function usDetailActive(camera, world) {
  return detailActive(camera, world) === "USA";
}
