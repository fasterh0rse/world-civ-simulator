// One record shape per map functionality. Shipped files and a contribution
// document both come through normalize(). A missing series stays null.
// A document that breaks the shape is refused with a reason. Nothing here
// invents a number or copies another country's value into a hole.

export const YIELD_KEYS = ["food", "production", "gold", "science", "culture"];

export const FUNCTIONALITIES = [
  "cities", "regions", "yields", "lenses", "resources",
  "roads", "railroads", "ports", "military", "wonders", "trade",
];

const fail = (reason) => ({ ok: false, reason });
const pass = (functionality, records) => ({ ok: true, functionality, records });

function isNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

function recordsOf(doc) {
  if (Array.isArray(doc)) return doc;
  if (doc && Array.isArray(doc.records)) return doc.records;
  return null;
}

function named(item, what) {
  if (!item || typeof item !== "object" || Array.isArray(item)) return `${what} must be an object`;
  if (typeof item.name !== "string" || !item.name.trim()) return `a ${what} needs a name`;
  return "";
}

function cityRecord(c) {
  const why = named(c, "city");
  if (why) return why;
  if (c.population != null && !isNum(c.population)) return `city ${c.name} population must be a number or null`;
  const hasLL = isNum(c.lon) && isNum(c.lat);
  const hasXY = isNum(c.x) && isNum(c.y);
  if ((c.lon != null || c.lat != null) && !hasLL) return `city ${c.name} needs both lon and lat`;
  if ((c.x != null || c.y != null) && !hasXY) return `city ${c.name} needs both x and y`;
  if (!hasLL && !hasXY) return `city ${c.name} needs lon/lat or map coordinates`;
  let yields = null;
  if (c.yields != null) {
    if (typeof c.yields !== "object" || Array.isArray(c.yields)) return `city ${c.name} yields must be an object or null`;
    yields = {};
    for (const key of YIELD_KEYS) {
      const v = c.yields[key];
      if (v != null && !isNum(v)) return `city ${c.name} yield ${key} must be a number or null`;
      yields[key] = v ?? null;
    }
  }
  return {
    ...c,
    id: c.id ?? null,
    name: c.name,
    population: c.population ?? null,
    lon: hasLL ? c.lon : null,
    lat: hasLL ? c.lat : null,
    x: hasXY ? c.x : null,
    y: hasXY ? c.y : null,
    yields,
    employed: c.employed ?? null,
    median_income: c.median_income ?? null,
    median_rent: c.median_rent ?? null,
    home_value: c.home_value ?? null,
    unemployment: c.unemployment ?? null,
    gdp: c.gdp ?? null,
  };
}

function regionRecord(s) {
  if (!s || typeof s !== "object" || Array.isArray(s)) return "a region must be an object";
  if (typeof s.name !== "string" || !s.name.trim()) return "a region needs a name";
  if (s.abbr != null && typeof s.abbr !== "string") return `region ${s.name} abbr must be a string or null`;
  if (s.population != null && !isNum(s.population)) return `region ${s.name} population must be a number or null`;
  return {
    ...s,
    name: s.name,
    abbr: s.abbr ?? null,
    population: s.population ?? null,
    cells: Array.isArray(s.cells) ? s.cells : null,
  };
}

function yieldBlock(doc) {
  let block = null;
  if (doc.functionality === "yields") block = doc.records && !Array.isArray(doc.records) ? doc.records : null;
  else if (doc.nation && doc.nation.yields && !Array.isArray(doc.nation.yields)) block = doc.nation.yields;
  else if (doc.yields && !Array.isArray(doc.yields)) block = doc.yields;
  if (!block) return fail("national yields are missing the five slots");
  const out = {};
  for (const key of YIELD_KEYS) {
    if (!Object.prototype.hasOwnProperty.call(block, key)) return fail(`national yields are missing ${key}`);
    if (block[key] != null && !isNum(block[key])) return fail(`national yield ${key} must be a number or null`);
    out[key] = block[key] ?? null;
  }
  return pass("yields", out);
}

function lensRecord(lens) {
  if (!lens || typeof lens !== "object" || Array.isArray(lens)) return "a lens must be an object";
  if (typeof lens.id !== "string" || !lens.id) return "a lens needs an id";
  if (typeof lens.name !== "string" || !lens.name.trim()) return "a lens needs a name";
  if (lens.values != null && !Array.isArray(lens.values)) return `lens ${lens.id} values must be an array or null`;
  return { ...lens, id: lens.id, name: lens.name, values: lens.values ?? null };
}

function resourceRecord(item) {
  const why = named(item, "resource");
  if (why) return why;
  if (typeof item.type !== "string" || !item.type) return `resource ${item.name} needs a type`;
  if (item.value != null && !isNum(item.value)) return `resource ${item.name} value must be a number or null`;
  return { ...item, name: item.name, type: item.type, value: item.value ?? null };
}

function lineRecord(item, what) {
  if (Array.isArray(item)) {
    if (item.length < 2 || !isNum(item[0]) || !isNum(item[1])) return `a ${what} link needs two cells`;
    return { cls: isNum(item[2]) ? item[2] : null, pts: null, links: item };
  }
  if (!item || typeof item !== "object") return `a ${what} record must be a line`;
  if (!Array.isArray(item.pts)) return `a ${what} line needs pts`;
  return { cls: item.cls ?? null, pts: item.pts, links: item.links ?? null };
}

function placeRecord(item, what) {
  const why = named(item, what);
  if (why) return why;
  const hasLL = isNum(item.lon) && isNum(item.lat);
  const hasXY = isNum(item.x) && isNum(item.y);
  if ((item.lon != null || item.lat != null) && !hasLL) return `${what} ${item.name} needs both lon and lat`;
  if ((item.x != null || item.y != null) && !hasXY) return `${what} ${item.name} needs both x and y`;
  if (!hasLL && !hasXY && !isNum(item.cell)) return `${what} ${item.name} needs a place`;
  return {
    ...item,
    name: item.name,
    lon: hasLL ? item.lon : (item.lon ?? null),
    lat: hasLL ? item.lat : (item.lat ?? null),
    x: hasXY ? item.x : (item.x ?? null),
    y: hasXY ? item.y : (item.y ?? null),
  };
}

function mapList(list, fn) {
  if (list == null) return { records: null };
  if (!Array.isArray(list)) return { error: "records must be a list" };
  const out = [];
  for (const item of list) {
    const row = fn(item);
    if (typeof row === "string") return { error: row };
    out.push(row);
  }
  return { records: out };
}

function roadsOf(doc, key, functionality) {
  if (doc == null) return pass(functionality, null);
  if (doc.functionality && doc.functionality !== functionality) return fail(`document is ${doc.functionality}, not ${functionality}`);
  const list = Array.isArray(doc) ? doc : (Array.isArray(doc.records) ? doc.records : (key && Array.isArray(doc[key]) ? doc[key] : null));
  if (list == null) {
    if (doc.functionality === functionality) return fail(`${functionality} needs a list of lines`);
    return pass(functionality, null);
  }
  const mapped = mapList(list, (item) => lineRecord(item, functionality === "railroads" ? "railroad" : "road"));
  if (mapped.error) return fail(mapped.error);
  return pass(functionality, mapped.records);
}

/**
 * functionality: one of FUNCTIONALITIES.
 * doc: a shipped file, null (series omitted), or {functionality, country?, records}.
 * Returns {ok:true, functionality, records} or {ok:false, reason}.
 */
export function normalize(functionality, doc) {
  if (!FUNCTIONALITIES.includes(functionality)) return fail(`unknown functionality ${functionality}`);
  if (doc == null) return pass(functionality, null);
  if (typeof doc !== "object") return fail("document must be a JSON object or list");
  if (doc.functionality && doc.functionality !== functionality) {
    return fail(`document is ${doc.functionality}, not ${functionality}`);
  }

  if (functionality === "cities") {
    const list = recordsOf(doc);
    if (!list) return fail("cities needs a list of records");
    const mapped = mapList(list, cityRecord);
    if (mapped.error) return fail(mapped.error);
    return pass("cities", mapped.records);
  }

  if (functionality === "regions") {
    const list = recordsOf(doc) || (Array.isArray(doc.states) ? doc.states : null);
    if (!list) return fail("regions needs a list of records");
    const mapped = mapList(list, regionRecord);
    if (mapped.error) return fail(mapped.error);
    return pass("regions", mapped.records);
  }

  if (functionality === "yields") return yieldBlock(doc);

  if (functionality === "lenses") {
    const list = Array.isArray(doc.lenses) ? doc.lenses : recordsOf(doc);
    if (!list) return fail("lenses needs a list of records");
    const mapped = mapList(list, lensRecord);
    if (mapped.error) return fail(mapped.error);
    return pass("lenses", mapped.records);
  }

  if (functionality === "resources") {
    const list = Array.isArray(doc.items) ? doc.items : recordsOf(doc);
    if (!list) return fail("resources needs a list of records");
    const mapped = mapList(list, resourceRecord);
    if (mapped.error) return fail(mapped.error);
    return pass("resources", mapped.records);
  }

  if (functionality === "roads") return roadsOf(doc, "roads", "roads");
  if (functionality === "railroads") return roadsOf(doc, "rail", "railroads");

  if (functionality === "ports") {
    const body = doc.records && !Array.isArray(doc.records) ? doc.records : doc;
    const ports = body.ports == null ? null : mapList(body.ports, (item) => placeRecord(item, "port"));
    const airports = body.airports == null ? null : mapList(body.airports, (item) => placeRecord(item, "airport"));
    if (ports?.error) return fail(ports.error);
    if (airports?.error) return fail(airports.error);
    if (ports == null && airports == null) return fail("ports needs a ports or airports list");
    return pass("ports", { ports: ports ? ports.records : null, airports: airports ? airports.records : null });
  }

  if (functionality === "military") {
    const list = Array.isArray(doc.installations) ? doc.installations : recordsOf(doc);
    if (!list) return fail("military needs a list of records");
    const mapped = mapList(list, (item) => {
      const why = named(item, "installation");
      if (why) return why;
      return { ...item, name: item.name };
    });
    if (mapped.error) return fail(mapped.error);
    return pass("military", mapped.records);
  }

  if (functionality === "wonders") {
    const list = Array.isArray(doc.wonders) ? doc.wonders : recordsOf(doc);
    if (!list) return fail("wonders needs a list of records");
    const mapped = mapList(list, (item) => {
      const why = named(item, "wonder");
      if (why) return why;
      return { ...item, name: item.name };
    });
    if (mapped.error) return fail(mapped.error);
    return pass("wonders", mapped.records);
  }

  if (functionality === "trade") {
    const list = Array.isArray(doc.routes) ? doc.routes : recordsOf(doc);
    if (!list) return fail("trade needs a list of records");
    const mapped = mapList(list, (item) => {
      if (!item || typeof item !== "object" || Array.isArray(item)) return "a trade route must be an object";
      const ends = (item.a != null && item.b != null) || (item.from != null && item.to != null);
      if (!ends) return "a trade route needs its two ends";
      if (item.value_musd != null && !isNum(item.value_musd)) return "a trade route value must be a number or null";
      return { ...item, a: item.a ?? null, b: item.b ?? null, value_musd: item.value_musd ?? null };
    });
    if (mapped.error) return fail(mapped.error);
    return pass("trade", mapped.records);
  }

  return fail(`unknown functionality ${functionality}`);
}

/** Rows the search box reads. Omitted fields stay null; nothing is filled from another country. */
export function readCitiesForSearch(records) {
  if (!records) return [];
  return records.map((c) => ({
    ...c,
    name: c?.name ?? null,
    population: c?.population ?? null,
    full: c?.full ?? null,
    median_income: c?.median_income ?? null,
    median_rent: c?.median_rent ?? null,
    home_value: c?.home_value ?? null,
    gdp: c?.gdp ?? null,
    unemployment: c?.unemployment ?? null,
  }));
}

/** Fetch one contribution document and run it through normalize. */
export async function loadFeed(url, fetchImpl = globalThis.fetch) {
  let response;
  try {
    response = await fetchImpl(String(url), { cache: "no-store" });
  } catch {
    return fail("feed could not be loaded");
  }
  if (!response?.ok) return fail(`feed was refused (HTTP ${response?.status ?? 0})`);
  let doc;
  try {
    doc = await response.json();
  } catch {
    return fail("feed is not a JSON document");
  }
  const functionality = doc?.functionality;
  if (typeof functionality !== "string" || !FUNCTIONALITIES.includes(functionality)) {
    return fail("feed is missing a known functionality");
  }
  const out = normalize(functionality, doc);
  if (out.ok) out.country = typeof doc.country === "string" ? doc.country.toUpperCase() : null;
  return out;
}
