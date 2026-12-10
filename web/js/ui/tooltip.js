import { esc, int, popShort, compact } from "../format.js";
import { formatLensValue } from "./lenses.js";
import { glyph } from "./icon.js";
import { FOREIGN } from "../world.js";
import { climateName } from "../climate.js";

const el = () => document.getElementById("tooltip");

const nameOf = (table, id) => table.find((t) => t.id === id)?.name;

export function showCellTooltip(mx, my, w, i, lens, showResources = true) {
  const raw = w.raw;
  const lines = [];
  const city = w.cityByCell.get(i);
  if (city) lines.push(`<b>${esc(city.name)}</b> <span class="muted">· ${popShort(city.population)} people</span>`);

  const wt = w.water[i];
  if (wt) {
    const depth = raw.elev[i] < 0 ? ` <span class="muted">· ${int(-raw.elev[i])} m deep</span>` : "";
    lines.push(`<b>${esc(nameOf(w.tables.water, wt) || "Water")}</b>${depth}`);
  } else {
    const climate = w.moisture && w.moisture[i] >= 0 ? climateName(w.moisture[i]) : null;
    const cover = w.cover[i] > 0 ? nameOf(w.tables.cover, w.cover[i]) : climate;
    const relief = w.relief[i] > 0 ? nameOf(w.tables.relief, w.relief[i]) : null;
    const terrain = [cover, relief].filter(Boolean).join(" · ") || (relief ?? "Land");
    lines.push(`<b>${esc(terrain)}</b> <span class="muted">· ${int(raw.elev[i])} m</span>`);
  }
  const o = raw.owner[i];
  const usState = w.usOwner && w.usOwner[i] >= 0 ? w.usOwner[i] : -1;
  if (usState >= 0 && w.usStates?.[usState]) {
    const countyIdx = w.usCounty?.[i];
    const county = countyIdx >= 0 && w.usCounties?.[countyIdx] ? w.usCounties[countyIdx].name + ", " : "";
    lines.push(`${esc(county)}${esc(w.usStates[usState].name)}`);
    if (lens) {
      const v = lens.values.length === w.grid.size ? lens.values[i] : (w.usCell && w.usCell[i] >= 0 ? lens.values[w.usCell[i]] : null);
      lines.push(`${glyph(lens, 13)} ${esc(lens.name)}: <b>${formatLensValue(lens, v)}</b>`);
    }
  } else if (o >= 0) {
    const countyIdx = raw.county?.[i];
    const county = countyIdx >= 0 && raw.counties?.[countyIdx] ? raw.counties[countyIdx].name + ", " : "";
    lines.push(`${esc(county)}${esc(raw.states[o].name)}`);
    if (lens && !w.usCell) lines.push(`${glyph(lens, 13)} ${esc(lens.name)}: <b>${formatLensValue(lens, lens.values[i])}</b>`);
  } else if (o === FOREIGN) {
    lines.push(raw.scope === "world"
      ? `<span class="muted">Land outside any mapped country</span>`
      : `<span class="muted">Beyond the borders (not mapped)</span>`);
  }
  const res = showResources && w.resources?.byCell.get(i);
  if (res) {
    for (const it of res.slice(0, 4)) {
      const t = w.resources.typeById.get(it.type);
      const num = it.value == null ? "" : Math.abs(it.value) < 1e6 ? int(it.value) : compact(it.value);
      const val = num ? ` · ${num}${t.unit ? " " + esc(t.unit) : ""}` : "";
      const kind = it.name && it.name !== t.name ? ` <span class="muted">· ${esc(t.name)}${val}</span>` : `<span class="muted">${val}</span>`;
      lines.push(`<span style="color:${esc(t.color || "#efe4c6")}">${glyph(t, 13)}</span> ${esc(it.name || t.name)}${kind}`);
    }
    if (res.length > 4) lines.push(`<span class="muted">+${res.length - 4} more</span>`);
  }
  if (city) lines.push(`<span class="muted">Click to open the city</span>`);
  else if (usState >= 0 && w.usStates?.[usState]) lines.push(`<span class="muted">Click to open ${esc(w.usStates[usState].name)}</span>`);
  else if (o >= 0) lines.push(`<span class="muted">Click to open ${esc(raw.states[o].name)}</span>`);
  show(mx, my, lines.join("<br>"));
}

/**
 * A tooltip with ready-made content: a string is HTML (escape any data yourself with format.js esc), {text} is
 * plain text. Used for registered static layers' tooltip(item).
 */
export function showHtmlTooltip(mx, my, content) {
  if (content == null || content === "") return hideTooltip();
  const html = typeof content === "string" ? content : esc(content.text ?? "");
  show(mx, my, html);
}

export function showCityTooltip(mx, my, city) {
  show(mx, my, `<b>${esc(city.full)}</b><br><span class="muted">Click to open the city</span>`);
}

function show(mx, my, html) {
  const t = el();
  t.innerHTML = html;
  t.hidden = false;
  const r = t.getBoundingClientRect();
  t.style.left = Math.max(4, Math.min(window.innerWidth - r.width - 8, mx + 16)) + "px";
  t.style.top = Math.max(4, Math.min(window.innerHeight - r.height - 8, my + 16)) + "px";
}

export function hideTooltip() {
  el().hidden = true;
}
