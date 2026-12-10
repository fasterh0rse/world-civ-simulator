// Climate colour for land that has no measured cover. The world map's hexes are
// elevation only, so a low desert (the Australian interior, the Sahara) was painted
// the same green as a rainy lowland. This is a circulation sketch, not a dataset:
// trades bring moisture from a wide ocean to the east, westerlies from the west,
// a mountain range shadows the downwind side, and the subtropical belt is dry
// unless that moisture actually arrives.
//
// Distances are hex steps along a parallel (one step is about 70 km).

import { mix } from "./color.js";

const WIDE = 10; // a water run shorter than this is a gulf or a lake, not an ocean fetch
const FAR = 999;

const clamp01 = (t) => (t < 0 ? 0 : t > 1 ? 1 : t);
const lerp = (a, b, t) => a + (b - a) * t;

/** How wet the latitude wants to be before distance and mountains. 0 dry, 1 wet. */
export function latitudeWetness(absLat) {
  const a = absLat;
  if (a < 8) return 0.96;
  if (a < 15) return lerp(0.96, 0.64, (a - 8) / 7);
  if (a < 20) return lerp(0.64, 0.30, (a - 15) / 5);
  if (a < 28) return lerp(0.30, 0.16, (a - 20) / 8);
  if (a < 36) return lerp(0.16, 0.58, (a - 28) / 8);
  if (a < 50) return lerp(0.58, 0.86, (a - 36) / 14);
  if (a < 62) return 0.86;
  if (a < 72) return lerp(0.86, 0.34, (a - 62) / 10);
  return 0.26;
}

function inlandDecay(absLat) {
  const a = absLat;
  if (a < 8) return 0.12;
  if (a < 16) return lerp(0.12, 0.42, (a - 8) / 8);
  if (a < 22) return lerp(0.42, 0.78, (a - 16) / 6);
  if (a < 30) return 0.78;
  if (a < 40) return lerp(0.78, 0.22, (a - 30) / 10);
  return 0.22;
}

/**
 * Per-cell wind context. `distE` / `distW` are hexes to water on that side.
 * `wideE` / `wideW` are 1 when that water run is ocean-sized. `blockE` / `blockW`
 * are hexes since a mountain on that side, or 255 when there is none.
 * `distAny` is hexes to the nearest water in any direction.
 */
export function windField(grid, water, relief, elev) {
  const { cols, rows, size } = grid;
  const distE = new Int16Array(size);
  const distW = new Int16Array(size);
  const wideE = new Uint8Array(size);
  const wideW = new Uint8Array(size);
  const blockE = new Uint8Array(size);
  const blockW = new Uint8Array(size);
  const NONE = 255;
  const distAny = new Int16Array(size);
  const isMtn = (i) => !water[i] && relief[i] >= 2 && elev[i] >= 650;

  for (let r = 0; r < rows; r++) {
    let last = -1, run = 0, shore = 0, since = NONE;
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      if (water[i]) {
        run++;
        last = c;
        since = NONE;
        distW[i] = 0;
      } else {
        if (run) { shore = run; run = 0; }
        distW[i] = last < 0 ? FAR : c - last;
        wideW[i] = shore >= WIDE ? 1 : 0;
        blockW[i] = since;
        if (isMtn(i)) since = 0;
        else if (since < NONE) since = Math.min(NONE, since + 1);
      }
    }
    last = -1; run = 0; shore = 0; since = NONE;
    for (let c = cols - 1; c >= 0; c--) {
      const i = r * cols + c;
      if (water[i]) {
        run++;
        last = c;
        since = NONE;
        distE[i] = 0;
      } else {
        if (run) { shore = run; run = 0; }
        distE[i] = last < 0 ? FAR : last - c;
        wideE[i] = shore >= WIDE ? 1 : 0;
        blockE[i] = since;
        if (isMtn(i)) since = 0;
        else if (since < NONE) since = Math.min(NONE, since + 1);
      }
    }
  }

  distAny.fill(FAR);
  const q = new Int32Array(size);
  let qh = 0, qt = 0;
  for (let i = 0; i < size; i++) {
    if (!water[i]) continue;
    distAny[i] = 0;
    for (let d = 0; d < 6; d++) {
      const j = grid.neighbour(i, d);
      if (j >= 0 && water[j] === 0 && distAny[j] > 1) {
        distAny[j] = 1;
        q[qt++] = j;
      }
    }
  }
  while (qh < qt) {
    const i = q[qh++];
    const nd = distAny[i] + 1;
    if (nd > 48) continue;
    for (let d = 0; d < 6; d++) {
      const j = grid.neighbour(i, d);
      if (j >= 0 && water[j] === 0 && distAny[j] > nd) {
        distAny[j] = nd;
        q[qt++] = j;
      }
    }
  }
  return { distE, distW, wideE, wideW, blockE, blockW, distAny };
}

/** Moisture 0..1 at one land cell. `wind` is a windField; `i` indexes it. */
export function moistureAt(lat, lon, elev, wind, i) {
  const a = Math.abs(lat);
  const distE = wind.distE[i], distW = wind.distW[i];
  const wideE = wind.wideE[i], wideW = wind.wideW[i];
  const blockE = wind.blockE[i], blockW = wind.blockW[i];
  const distAny = wind.distAny[i];
  // Equator and the savanna belt take whichever ocean is nearer. The subtropical
  // trades come from the east; the westerlies from the west.
  const trades = a >= 16 && a < 34;
  const dist = a < 16 ? Math.min(distE, distW) : trades ? distE : distW;
  const since = a < 16 ? 255 : trades ? blockE : blockW;
  const reach = trades && a >= 18 && a < 30 ? 16 : 48;
  const inland = clamp01(dist / reach);
  let m = latitudeWetness(a) * (1 - inlandDecay(a) * inland);
  // A range dries the land downwind of it, not the shore it faces. The shadow
  // fades within about a thousand kilometres (the Great Basin, not all of Kansas).
  if (since < 5 && dist > 6) m *= lerp(0.32, 0.8, since / 5);

  // A wide ocean to the east, with no range just upwind, carries trade moisture
  // inland. Australia's Divide sets the shadow, so the outback does not get this.
  if (a >= 10 && a < 40 && wideE && blockE > 10 && distE < FAR) {
    const span = a >= 18 && a < 29 ? 11 : 24;
    if (distE <= span) {
      const coast = 1 - distE / (span + 2);
      const target = a >= 18 && a < 29 ? 0.56 : 0.8;
      m = Math.max(m, lerp(m, target, coast));
    }
  }
  // West-coast woodland just off the desert (Perth, central Chile, California).
  if (a >= 30 && a < 44 && wideW && distW <= 5) m = Math.max(m, 0.5);
  // Westerly shores: Europe, the Pacific Northwest, southern Chile, Tasmania.
  if (a >= 36 && wideW && distW <= 6) m = Math.max(m, 0.78);
  // Far side of a continent in the westerlies, once the mountain shadow has
  // faded: prairie, then forest toward the eastern ocean. Central Asia is left
  // out; its interior stays dry.
  if (since >= 8 && a >= 34 && a < 55 && wideE && distE > 12 && distE < 45 && !(lon > 60 && lon < 130)) {
    m = Math.max(m, lerp(0.42, 0.7, 1 - distE / 45));
  }
  // A nearby sea that is north or south of the cell (Mediterranean, Gulf).
  // Not in the hot-desert latitudes: the Namib, the Atacama and the Nullarbor
  // are arid right up to the water.
  if (distAny <= 3 && (a < 17 || a > 32)) m = Math.max(m, a > 50 ? 0.72 : 0.5);

  // Asian summer monsoon: south and east Asia stay wet inland of the desert belt.
  if (lat > 15 && lat < 34 && lon > 97 && lon < 140) m = Math.max(m, lat > 28 ? 0.62 : 0.68);
  // Indian monsoon, except the Thar in the northwest.
  if (lat > 7 && lat < 28 && lon > 70 && lon < 92 && !(lat > 23 && lon < 76)) m = Math.max(m, 0.55);

  // The Asian interior is dry because it is far from every ocean, not because of
  // one range. The same latitude in North America is prairie.
  if (lat > 35 && lat < 52 && lon > 73 && lon < 122 && distE > 15 && distW > 15) m = Math.min(m, 0.26);

  if (elev > 1800) m *= lerp(1, 0.6, clamp01((elev - 1800) / 1600));
  return clamp01(m);
}

const TONE = [
  [0, [196, 168, 108]],
  [0.22, [184, 152, 94]],
  [0.36, [166, 146, 84]],
  [0.48, [158, 156, 76]],
  [0.6, [124, 148, 64]],
  [0.74, [78, 122, 52]],
  [0.88, [54, 102, 46]],
  [1, [42, 86, 40]],
];

function tone(m) {
  if (m <= 0) return TONE[0][1];
  for (let k = 1; k < TONE.length; k++) {
    if (m <= TONE[k][0]) {
      const [e0, c0] = TONE[k - 1], [e1, c1] = TONE[k];
      return mix(c0, c1, (m - e0) / (e1 - e0));
    }
  }
  return TONE[TONE.length - 1][1];
}

/** [r, g, b] for a moisture reading. High ground fades toward rock, then snow. */
export function climateRGB(m, elev) {
  let c = tone(m);
  if (elev > 700) c = mix(c, [158, 142, 116], clamp01((elev - 700) / 2000) * 0.55);
  if (elev > 3000) c = mix(c, [220, 224, 222], clamp01((elev - 3000) / 1200) * 0.7);
  return c;
}

/** Short name for a hover hint. Measured cover still wins when the cell has one. */
export function climateName(m) {
  if (m < 0.28) return "Desert";
  if (m < 0.42) return "Scrub";
  if (m < 0.58) return "Grassland";
  if (m < 0.74) return "Woodland";
  return "Forest";
}
