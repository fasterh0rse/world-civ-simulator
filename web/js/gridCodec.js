// Compact resident columns for the world map. globe.json stores owner, elevation,
// water, relief and cover as ordinary JSON numbers (8 bytes each once parsed).
// The page keeps this typed-array copy and drops the plain arrays. A cell query
// still returns the same integers the file shipped.

function column(src, n, Ctor) {
  const out = new Ctor(n);
  for (let i = 0; i < n; i++) out[i] = src[i];
  return out;
}

/**
 * doc: a parsed globe.json (or any object with grid plus the five columns).
 * Returns compact columns and cell(i) → {owner, elevation, water, relief, cover}.
 * Does not mutate doc.
 */
export function decodeWorldGrid(doc) {
  const cols = doc.grid.cols;
  const rows = doc.grid.rows;
  const n = cols * rows;
  const owner = column(doc.owner, n, Int16Array);
  const elev = column(doc.elev, n, Int16Array);
  const water = column(doc.water, n, Uint8Array);
  const relief = column(doc.relief, n, Uint8Array);
  const cover = column(doc.cover, n, Uint8Array);
  const residentBytes = owner.byteLength + elev.byteLength + water.byteLength + relief.byteLength + cover.byteLength;
  function cell(i) {
    return {
      owner: owner[i],
      elevation: elev[i],
      water: water[i],
      relief: relief[i],
      cover: cover[i],
    };
  }
  return { n, owner, elev, elevation: elev, water, relief, cover, residentBytes, cell };
}

/** Replace the five plain columns on doc with the compact ones so the plain arrays can be collected. */
export function installWorldGrid(doc) {
  const grid = decodeWorldGrid(doc);
  doc.owner = grid.owner;
  doc.elev = grid.elev;
  doc.water = grid.water;
  doc.relief = grid.relief;
  doc.cover = grid.cover;
  return grid;
}

/** Optional packed form of the five columns. The page does not need this on disk. */
export function encodeWorldGridBytes(doc) {
  const grid = decodeWorldGrid(doc);
  const bytes = new Uint8Array(grid.residentBytes);
  let o = 0;
  const write = (arr) => {
    bytes.set(new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength), o);
    o += arr.byteLength;
  };
  write(grid.owner);
  write(grid.elev);
  bytes.set(grid.water, o); o += grid.water.byteLength;
  bytes.set(grid.relief, o); o += grid.relief.byteLength;
  bytes.set(grid.cover, o);
  return bytes;
}
