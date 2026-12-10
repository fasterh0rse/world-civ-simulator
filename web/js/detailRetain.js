// Which one country's detail is decoded, and when that graph is dropped.
// The raw documents stay, so a return visit does not transfer the files again.
// Lens value columns are not copied here: the page builds one column when that
// lens is shown.

import { detailActive } from "./usDetail.js";

export const DETAIL_FILES = [
  "cities", "states", "nation", "lenses", "sources", "resources",
  "infrastructure", "military", "wonders", "trade",
];

/** The decoded view of one country's raw documents. No lens column is expanded. */
export function snapshotDetail(raw) {
  const infra = raw?.infrastructure || null;
  return {
    cities: Array.isArray(raw?.cities) ? raw.cities : null,
    yields: raw?.nation?.nation?.yields ?? null,
    lensColumns: null,
    layers: {
      roads: infra?.roads ?? null,
      rail: infra?.rail ?? null,
      ports: infra?.ports ?? null,
      airports: infra?.airports ?? null,
      military: raw?.military?.installations ?? null,
      wonders: raw?.wonders?.wonders ?? null,
      trade: raw?.trade?.routes ?? null,
    },
  };
}

/**
 * load(iso, name) → document (or null). Called once per file per country.
 * decode(iso, raw) → the view snapshotDetail returns (cities, yields, lensColumns, layers).
 */
export function createDetailSession({ load, decode } = {}) {
  const kept = new Map();
  const inflight = new Map();
  const transfers = [];
  let live = null;
  let syncing = null;
  const decodeFn = decode || ((iso, raw) => snapshotDetail(raw));

  function release() {
    live = null;
  }

  function prime(iso) {
    if (!iso) return Promise.resolve(null);
    if (kept.has(iso)) return Promise.resolve(kept.get(iso));
    if (inflight.has(iso)) return inflight.get(iso);
    const job = (async () => {
      const pack = {};
      for (const name of DETAIL_FILES) {
        transfers.push(`${iso}:${name}`);
        pack[name] = await load(iso, name);
      }
      kept.set(iso, pack);
      inflight.delete(iso);
      return pack;
    })().catch((err) => {
      inflight.delete(iso);
      throw err;
    });
    inflight.set(iso, job);
    return job;
  }

  function hold(iso, view) {
    live = {
      iso,
      cities: view?.cities ?? null,
      yields: view?.yields ?? null,
      lensColumns: view?.lensColumns ?? null,
      layers: view?.layers ?? null,
    };
    return live;
  }

  function sync(camera, world) {
    const iso = detailActive(camera, world);
    if (!iso) {
      release();
      return Promise.resolve(null);
    }
    if (live?.iso === iso) return Promise.resolve(live);
    if (syncing?.iso === iso) return syncing.promise;
    const promise = (async () => {
      const raw = await prime(iso);
      if (detailActive(camera, world) !== iso) return null;
      const view = await decodeFn(iso, raw);
      if (detailActive(camera, world) !== iso) return null;
      return hold(iso, view);
    })().finally(() => {
      if (syncing?.promise === promise) syncing = null;
    });
    syncing = { iso, promise };
    return promise;
  }

  return {
    prime,
    hold,
    sync,
    release,
    live: () => live,
    transfers: () => transfers.slice(),
    raw: (iso) => kept.get(iso) ?? null,
  };
}
