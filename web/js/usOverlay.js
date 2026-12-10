// Turn the shipped United States datasets (Albers km, 25 km cells) into positions
// on the world hex map. The page draws globe.json always; this overlay is attached
// only while the view is zoomed into the United States.

import { makeGrid } from "./hex.js";
import { STATE_PALETTE } from "./color.js";
import {
  US_GRID,
  isUnitedStatesLand,
  lonLatToAlbers,
  placeUsPoint,
  worldToLonLat,
} from "./usDetail.js";

/**
 * globe: the globe.json document (the map on screen).
 * usWorld: world.json (US ownership, counties, land-cover shares). Not drawn.
 * packs: {cities, lenses, resources, states} already fetched. May be null.
 */
export function prepareUsOverlay(globe, usWorld, packs = {}) {
  const grid = makeGrid(globe.grid);
  const usGrid = makeGrid(US_GRID);
  const n = grid.size;
  const usN = usGrid.size;
  const usToGlobe = new Int32Array(usN).fill(-1);
  for (let i = 0; i < usN; i++) {
    const p = placeUsPoint(usGrid.cx(i), usGrid.cy(i), globe);
    usToGlobe[i] = p.usLand ? p.cell : -1;
  }

  const usCell = new Int32Array(n).fill(-1);
  const usOwner = new Int32Array(n).fill(-1);
  const usCounty = new Int32Array(n).fill(-1);
  const owner = usWorld.owner || [];
  const county = usWorld.county || [];
  for (let i = 0; i < n; i++) {
    if (!isUnitedStatesLand(globe, i)) continue;
    const ll = worldToLonLat(grid.cx(i), grid.cy(i), globe.projection);
    const ab = lonLatToAlbers(ll.lon, ll.lat);
    const c = usGrid.cellAt(ab.x, ab.y);
    if (c < 0) continue;
    usCell[i] = c;
    const st = owner[c];
    usOwner[i] = st >= 0 ? st : -1;
    const co = county[c];
    usCounty[i] = co >= 0 ? co : -1;
  }

  const mapCell = (u) => (Number.isInteger(u) && u >= 0 && u < usN ? usToGlobe[u] : -1);
  const mapCells = (arr) => {
    const out = [];
    const seen = new Set();
    for (const u of arr || []) {
      const g = mapCell(u);
      if (g >= 0 && !seen.has(g)) {
        seen.add(g);
        out.push(g);
      }
    }
    return out;
  };
  const mapPath = (arr) => {
    const out = [];
    for (const u of arr || []) {
      const g = mapCell(u);
      if (g < 0 || out[out.length - 1] === g) continue;
      out.push(g);
    }
    return out;
  };
  const mapLinks = (links) => {
    const out = [];
    for (const link of links || []) {
      const a = mapCell(link[0]);
      const b = mapCell(link[1]);
      if (a < 0 || b < 0 || a === b) continue;
      out.push([a, b, ...link.slice(2)]);
    }
    return out;
  };
  function remapPoint(obj) {
    if (!obj || !Number.isFinite(obj.x) || !Number.isFinite(obj.y)) return obj;
    const p = placeUsPoint(obj.x, obj.y, globe);
    const next = { ...obj, x: p.x, y: p.y };
    if (Number.isInteger(obj.cell)) next.cell = p.usLand ? p.cell : mapCell(obj.cell);
    if (Array.isArray(obj.cells)) next.cells = mapCells(obj.cells);
    return next;
  }

  const cities = (packs.cities || []).map((c) => {
    const p = placeUsPoint(c.x, c.y, globe);
    const footprint = mapCells(c.footprint);
    if (p.usLand && !footprint.includes(p.cell)) footprint.unshift(p.cell);
    return { ...c, x: p.x, y: p.y, cell: p.usLand ? p.cell : footprint[0] ?? -1, footprint };
  }).filter((c) => c.cell >= 0).sort((a, b) => (b.population || 0) - (a.population || 0));

  let resources = null;
  if (packs.resources && Array.isArray(packs.resources.items)) {
    resources = {
      ...packs.resources,
      items: packs.resources.items.map(remapPoint).filter((it) => it.cell >= 0),
    };
  }

  // Keep each lens on its own grid. The page projects the one lens on screen
  // onto globe cells; the other eighteen columns stay unexpanded.
  const lenses = packs.lenses && Array.isArray(packs.lenses.lenses) ? packs.lenses : { vintage: "", groups: [], lenses: [] };

  const pct = {};
  for (const [k, arr] of Object.entries(usWorld.pct || {})) {
    if (!Array.isArray(arr)) continue;
    const out = new Array(n).fill(0);
    for (let i = 0; i < n; i++) if (usCell[i] >= 0) out[i] = arr[usCell[i]] || 0;
    pct[k] = out;
  }

  const stateLines = [];
  for (let i = 0; i < n; i++) {
    const a = usOwner[i];
    if (a < 0) continue;
    const cx = grid.cx(i), cy = grid.cy(i);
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

  const usStates = usWorld.states || [];
  const labels = [];
  const acc = usStates.map(() => ({ x: 0, y: 0, n: 0, x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity }));
  for (let i = 0; i < n; i++) {
    const s = usOwner[i];
    if (s < 0 || !acc[s]) continue;
    const x = grid.cx(i), y = grid.cy(i);
    const a = acc[s];
    a.x += x; a.y += y; a.n++;
    if (x < a.x0) a.x0 = x;
    if (y < a.y0) a.y0 = y;
    if (x > a.x1) a.x1 = x;
    if (y > a.y1) a.y1 = y;
  }
  usStates.forEach((st, s) => {
    const a = acc[s];
    if (!a.n) return;
    const span = Math.min(a.x1 - a.x0, a.y1 - a.y0);
    labels.push({
      state: s, text: st.name, x: a.x / a.n, y: a.y / a.n, angle: 0,
      size: Math.max(36, Math.min(140, (span || grid.R * 2) * 0.28)), depth: 1,
    });
  });

  // STATE_PALETTE entries are already [r, g, b]. Parsing them again collapses every state to near-black.
  const usStateColor = usStates.map((_, i) => STATE_PALETTE[i % STATE_PALETTE.length]);

  function stateRef(ref) {
    if (ref == null) return -1;
    if (typeof ref === "number") return ref >= 0 && ref < usStates.length ? ref : -1;
    if (typeof ref === "object") return stateRef(ref.abbr ?? ref.fips ?? ref.index ?? null);
    const s = String(ref).trim();
    if (!s) return -1;
    if (/^\d{1,2}$/.test(s)) {
      const fips = s.padStart(2, "0");
      const i = usStates.findIndex((st) => st.fips === fips);
      if (i >= 0) return i;
    }
    const up = s.toUpperCase();
    const byAbbr = usStates.findIndex((st) => st.abbr === up || st.fips === up);
    if (byAbbr >= 0) return byAbbr;
    const name = s.toLowerCase().replace(/[_+]/g, " ");
    return usStates.findIndex((st) => (st.name || "").toLowerCase() === name);
  }

  function remap(name, data) {
    if (!data) return data;
    if (name === "infrastructure") {
      return { ...data, roads: mapLinks(data.roads), rail: mapLinks(data.rail),
        ports: (data.ports || []).map(remapPoint), airports: (data.airports || []).map(remapPoint) };
    }
    if (name === "military") {
      return {
        ...data,
        installations: (data.installations || []).map(remapPoint),
        ranges: (data.ranges || []).map((r) => ({ ...r, cells: mapCells(r.cells) })),
      };
    }
    if (name === "wonders") {
      return { ...data, wonders: (data.wonders || []).map(remapPoint) };
    }
    if (name === "trade") {
      return {
        ...data,
        zones: (data.zones || []).map((z) => ({ ...z, anchor: z.anchor ? remapPoint(z.anchor) : z.anchor })),
        routes: (data.routes || []).map((r) => ({ ...r, path: mapPath(r.path) })),
      };
    }
    if (name === "resources") return resources || data;
    if (name === "counties" && Array.isArray(data.columns) && Array.isArray(data.rows)) {
      const k = data.columns.indexOf("cell");
      if (k < 0) return data;
      return {
        ...data,
        rows: data.rows.map((row) => {
          const copy = row.slice();
          const g = mapCell(copy[k]);
          copy[k] = g >= 0 ? g : null;
          return copy;
        }),
      };
    }
    return data;
  }

  return {
    cities, resources, lenses, pct, usCell, usOwner, usCounty, usToGlobe,
    stateLines, labels, usStateColor, usStates,
    usCounties: usWorld.counties || [],
    states: Array.isArray(packs.states) ? packs.states : null,
    stateRef, remap,
  };
}
