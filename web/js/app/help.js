// Keyboard & mouse cheat-sheet.
import { icon } from "../ui/icon.js";

const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
const MOD = isMac ? "⌘" : "Ctrl";

const ROWS = [
  ["Move", [
    [["Drag", "←↑→↓", "WASD"], "Pan the map"],
    [["Scroll", "+", "–"], "Zoom in and out"],
    [["Double-click"], "Zoom in on a spot"],
    [["Two fingers"], "Pinch to zoom, drag to pan (touch)"],
    [["Minimap"], "Click or drag to jump"],
  ]],
  ["Explore", [
    [["Click city"], "Open the city screen"],
    [["Click land"], "Open that state"],
    [["/", `${MOD} K`], "Search cities and states"],
    [["L", "Shift L"], "Next / previous lens"],
    [["Legend"], "Hover or drag the scale to show only that range"],
    [["R"], "Show or hide resources"],
  ]],
  ["Panels", [
    [["?"], "This help"],
    [["Esc"], "Close help, search, Almanac, then the panel"],
  ]],
];

const GLOBE_ROWS = [
  ["Move", ROWS[0][1]],
  ["Explore", [
    [["Click land"], "Open that country"],
    [["/", `${MOD} K`], "Search countries"],
    [["Zoom in"], "On the United States, China, Germany, Japan or the United Kingdom: cities, yields, lenses and layers"],
    [["Esc"], "Close help, search, Almanac, then the panel"],
  ]],
];

export function initHelp(globe = false) {
  const modal = document.getElementById("help");
  const none = { open() {}, close() {}, toggle() {}, setDetail() {}, get isOpen() { return false; } };
  if (!modal) return none;
  const card = modal.querySelector(".help-card");
  let restore = null;
  // World view explains countries. Zoomed into the United States, the original rows
  // (cities, states, lenses, resources) replace them.
  function render(usDetail) {
    const rows = usDetail ? ROWS : GLOBE_ROWS;
    const focused = document.activeElement?.closest?.("#help");
    card.innerHTML = `
    <button class="icon-btn help-close" data-close aria-label="Close help">${icon("close", "✕", { size: 13 })}</button>
    <h2 id="help-title">${icon("help", "?", { size: 22 })}<span>Controls</span></h2>
    <div class="help-cols">${rows.map(([title, items]) => `
      <section><h3>${title}</h3>${items.map(([keys, what]) => `
        <div class="help-row"><span class="keys">${keys.map((k) => `<kbd>${k}</kbd>`).join("")}</span><span>${what}</span></div>`).join("")}
      </section>`).join("")}</div>
    <p class="help-foot">Every number traces back to public data: open the <b>Almanac</b> for sources.
      The link in the address bar always reopens this exact view.
      Source code: <a href="https://github.com/fasterh0rse/world-civ-simulator" target="_blank" rel="noopener">on GitHub</a> (MIT; run it with uv, see its README).</p>`;
    if (focused) card.querySelector("[data-close]")?.focus();
  }
  render(!globe);

  const close = () => {
    if (modal.hidden) return;
    modal.hidden = true;
    if (restore && document.contains(restore)) restore.focus();
    restore = null;
  };
  modal.addEventListener("click", (e) => {
    if (e.target === modal || e.target.closest("[data-close]")) close();
  });
  modal.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    e.preventDefault(); // the only focusable control is the close button
    card.querySelector("[data-close]").focus();
  });

  return {
    open() {
      if (!modal.hidden) return;
      restore = document.activeElement;
      modal.hidden = false;
      card.querySelector("[data-close]").focus();
    },
    close,
    toggle() { modal.hidden ? this.open() : close(); },
    setDetail(on) { render(!!on); },
    get isOpen() { return !modal.hidden; },
  };
}
