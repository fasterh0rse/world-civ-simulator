// Place one country's published cities, regions and map layers onto the world
// hex map. The page draws globe.json always; this overlay is attached only
// while the view is zoomed into that country. Records keep their lon/lat.
// Cells are chosen here, with the same placer the tests call.

import { makeGrid } from "./hex.js";
import { STATE_PALETTE } from "./color.js";
import { ownerIso, placeCountryPoint } from "./usDetail.js";

const LINK_CAP = 8000;

function stateRefOf(states) {
  return function stateRef(ref) {
    if (ref == null) return -1;
    if (typeof ref === "number") return ref >= 0 && ref < states.length ? ref : -1;
    if (typeof ref === "object") return stateRef(ref.abbr ?? ref.fips ?? ref.name ?? null);
    const s = String(ref).trim();
    if (!s) return -1;
    const up = s.toUpperCase();
    const byAbbr = states.findIndex((st) => st.abbr === up || st.fips === up || st.abbr === s);
    if (byAbbr >= 0) return byAbbr;
    const name = s.toLowerCase();
    return states.findIndex((st) => (st.name || "").toLowerCase() === name);
  };
}

function placePoint(obj, iso, globe, opts) {
  if (!obj) return obj;
  const lon = obj.lon ?? obj.longitude;
  const lat = obj.lat ?? obj.latitude;
  if (!Number.isFinite(lon) || !Number.isFinite(lat)) return { ...obj, cell: -1 };
  const p = placeCountryPoint(lon, lat, opts?.iso || iso, globe, opts);
  if (!p.onLand) return { ...obj, cell: -1, x: p.x, y: p.y };
  return { ...obj, x: p.x, y: p.y, cell: p.cell };
}

function cellOf(lon, lat, iso, globe) {
  const p = placeCountryPoint(lon, lat, iso, globe, { maxRing: 2 });
  return p.onLand ? p.cell : -1;
}

function linksFromLines(lines, iso, globe, fallbackCls) {
  const grid = makeGrid(globe.grid);
  const out = [];
  const seen = new Set();
  const own = (cell) => cell >= 0 && ownerIso(globe, cell) === iso;
  for (const line of lines || []) {
    if (out.length >= LINK_CAP) break;
    const pts = Array.isArray(line) ? line : line.pts;
    const cls = Array.isArray(line) ? fallbackCls : (line.cls ?? fallbackCls);
    let prev = -1;
    for (const pt of pts || []) {
      const lon = Array.isArray(pt) ? pt[0] : pt?.lon;
      const lat = Array.isArray(pt) ? pt[1] : pt?.lat;
      const cell = cellOf(lon, lat, iso, globe);
      if (!own(cell)) {
        prev = -1;
        continue;
      }
      if (prev < 0) {
        prev = cell;
        continue;
      }
      if (prev === cell) continue;
      let cur = prev;
      let guard = 0;
      while (cur !== cell && guard++ < 80 && out.length < LINK_CAP) {
        const tx = grid.cx(cell);
        const ty = grid.cy(cell);
        let best = -1;
        let bestD = Infinity;
        for (let d = 0; d < 6; d++) {
          const j = grid.neighbour(cur, d);
          if (!own(j)) continue;
          const dx = grid.cx(j) - tx;
          const dy = grid.cy(j) - ty;
          const dist = dx * dx + dy * dy;
          if (dist < bestD) {
            bestD = dist;
            best = j;
          }
        }
        if (best < 0) break;
        const a = Math.min(cur, best);
        const b = Math.max(cur, best);
        const key = `${a},${b},${cls}`;
        if (!seen.has(key)) {
          seen.add(key);
          out.push([cur, best, cls]);
        }
        if (best === cur) break;
        const before = (grid.cx(cur) - tx) ** 2 + (grid.cy(cur) - ty) ** 2;
        const after = (grid.cx(best) - tx) ** 2 + (grid.cy(best) - ty) ** 2;
        cur = best;
        if (after >= before && cur !== cell) break;
      }
      prev = cur === cell ? cell : -1;
    }
  }
  return out;
}

/**
 * globe: the globe.json document.
 * pack: {iso, cities, states, lenses, resources}. Cities and sites carry lon/lat.
 * Returns the same shape as prepareUsOverlay so the page can show either one.
 */
export function prepareCountryOverlay(globe, pack = {}) {
  const iso = String(pack.iso || "").toUpperCase();
  const grid = makeGrid(globe.grid);
  const n = grid.size;
  const states = Array.isArray(pack.states) ? pack.states : [];
  const usOwner = new Int32Array(n).fill(-1);
  const usCell = new Int32Array(n).fill(-1);
  const usCounty = new Int32Array(n).fill(-1);
  states.forEach((st, s) => {
    for (const c of st.cells || []) if (c >= 0 && c < n) usOwner[c] = s;
  });

  const usStateColor = states.map((_, i) => STATE_PALETTE[i % STATE_PALETTE.length]);
  const usStates = states.map((st) => ({
    name: st.name, abbr: st.abbr, fips: st.fips || st.abbr, level: st.level, levelPlural: st.levelPlural,
  }));

  const stateLines = [];
  for (let i = 0; i < n; i++) {
    const a = usOwner[i];
    if (a < 0) continue;
    const cx = grid.cx(i);
    const cy = grid.cy(i);
    for (let d = 0; d < 6; d++) {
      const j = grid.neighbour(i, d);
      if (j < i) continue;
      const b = j < 0 ? -1 : usOwner[j];
      if (b < 0 || b === a) continue;
      const [ax, ay] = grid.corners[d];
      const [bx, by] = grid.corners[(d + 1) % 6];
      stateLines.push(cx + ax, cy + ay, cx + bx, cy + by);
    }
  }

  const labels = [];
  const acc = states.map(() => ({ x: 0, y: 0, n: 0, x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity }));
  for (let i = 0; i < n; i++) {
    const s = usOwner[i];
    if (s < 0 || !acc[s]) continue;
    const x = grid.cx(i);
    const y = grid.cy(i);
    const a = acc[s];
    a.x += x; a.y += y; a.n++;
    if (x < a.x0) a.x0 = x;
    if (y < a.y0) a.y0 = y;
    if (x > a.x1) a.x1 = x;
    if (y > a.y1) a.y1 = y;
  }
  states.forEach((st, s) => {
    const a = acc[s];
    if (!a.n) return;
    const span = Math.min(a.x1 - a.x0, a.y1 - a.y0);
    labels.push({
      state: s, text: st.name, x: a.x / a.n, y: a.y / a.n, angle: 0,
      size: Math.max(28, Math.min(120, (span || grid.R * 2) * 0.28)), depth: 1,
    });
  });

  const cities = (pack.cities || []).map((c) => {
    const p = placeCountryPoint(c.lon, c.lat, iso, globe, { coastal: c.coastal });
    if (!p.onLand) return null;
    return { ...c, x: p.x, y: p.y, cell: p.cell, footprint: [p.cell] };
  }).filter(Boolean).sort((a, b) => (b.population || 0) - (a.population || 0));

  // Domain from the city populations. The per-cell column is built when that
  // lens is shown, not for every lens up front.
  const nums = cities.map((c) => c.population).filter((v) => v > 0);
  const d0 = nums.length ? Math.min(...nums) : 1;
  const d1 = nums.length ? Math.max(...nums) : 10;
  const domain = d1 > d0 ? [d0, d1] : [Math.max(1, d0 / 2), d0 * 2];

  const lensFile = pack.lenses && Array.isArray(pack.lenses.lenses) ? pack.lenses : { vintage: "", groups: [], lenses: [] };
  const lenses = {
    ...lensFile,
    lenses: lensFile.lenses.map((lens) => (
      Array.isArray(lens.values) ? lens : { ...lens, domain: lens.domain || domain, scale: lens.scale || "log" }
    )),
  };

  let resources = null;
  if (pack.resources && Array.isArray(pack.resources.items)) {
    resources = {
      ...pack.resources,
      items: pack.resources.items.map((it) => placePoint(it, iso, globe)).filter((it) => it.cell >= 0),
    };
  }

  function remap(name, data) {
    if (!data) return data;
    if (name === "infrastructure") {
      return {
        ...data,
        roads: linksFromLines(data.roads, iso, globe, 1),
        rail: linksFromLines(data.rail, iso, globe, 1),
        ports: (data.ports || []).map((p) => placePoint(p, iso, globe, { coastal: true })).filter((p) => p.cell >= 0),
        airports: (data.airports || []).map((p) => placePoint(p, iso, globe)).filter((p) => p.cell >= 0),
      };
    }
    if (name === "military") {
      return {
        ...data,
        installations: (data.installations || []).map((p) => placePoint(p, iso, globe)).filter((p) => p.cell >= 0),
        ranges: data.ranges || [],
      };
    }
    if (name === "wonders") {
      return {
        ...data,
        wonders: (data.wonders || []).map((p) => placePoint(p, iso, globe)).filter((p) => p.cell >= 0),
      };
    }
    if (name === "trade") {
      const routes = [];
      for (const r of data.routes || []) {
        const from = r.from || [];
        const to = r.to || [];
        const a = placeCountryPoint(from[0], from[1], iso, globe);
        const b = placeCountryPoint(to[0], to[1], r.toIso || iso, globe, { maxRing: 6 });
        if (!a.onLand || !b.onLand || a.cell === b.cell) continue;
        routes.push({ ...r, path: [a.cell, b.cell] });
      }
      return { ...data, routes };
    }
    return data;
  }

  return {
    usCell, usOwner, usCounty, usStateColor, usStates, usCounties: null, pct: {},
    stateLines, labels, cities, resources, lenses, remap, stateRef: stateRefOf(usStates),
    regionNoun: states[0]?.level || "Region",
    regionPlural: states[0]?.levelPlural || "regions",
  };
}
