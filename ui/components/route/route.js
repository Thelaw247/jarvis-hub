// <jv-route>: the way between two places in a glass window (window type "route", v0.49.0; his ask of 13 Dec after
// Huw's Rose). Set .win = a window whose data follows contracts/route.schema.json.
//   the two names · the distance and the time as the window's hero · the line of the route, north up, start as a
//   ring and the end as a filled dot · one button that opens the full map in his own browser
// The line is drawn from numbers (an SVG path built here, never markup from outside); no map pictures are
// loaded, so this window contacts nobody. Nothing moves.
import { css, html, Jv } from "../../core/dom.js";
import { el, registerGallery } from "../../core/scenes.js";
import { registerWindowKind } from "../../core/window-kinds.js";
import { openInBrowser } from "../web-frame/web-frame.js";

css(import.meta.url);

const MODE = { drive: "By car", bike: "By bike", walk: "On foot" };
export const timeWords = (minutes) => { const h = Math.floor(minutes / 60), m = minutes % 60; return h && m ? `${h} h ${m} min` : h ? `${h} h` : `${m} min`; };
/** The path for a line of [x, y] whole numbers in the 1000 box. Anything that is not a number is left out. Pure. */
export function routePath(line = []) {
  const pts = line.filter((p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1])).map(([x, y]) => [Math.max(0, Math.min(1000, Math.round(x))), Math.max(0, Math.min(1000, Math.round(y)))]);
  return { d: pts.map(([x, y], i) => `${i ? "L" : "M"}${x} ${y}`).join(" "), start: pts[0] || null, end: pts[pts.length - 1] || null };
}
const mapsLink = (url) => (/^https:\/\/www\.google\.com\/maps\/dir\/\?/.test(String(url || "")) ? url : "");

class RouteWindow extends Jv {
  static props = ["win"];
  setup() { this.addEventListener("click", (e) => { const link = e.target.closest("[data-open]")?.dataset.open; if (link && mapsLink(link)) openInBrowser(link); }); }
  render() {
    const d = this.win?.data || {};
    const { d: path, start, end } = routePath(d.line);
    if (!path || !start) return html`<p class="jv-muted">No route to show.</p>`;
    const said = `${MODE[d.mode] || MODE.drive}: ${d.km} kilometres, about ${timeWords(Number(d.minutes) || 0)}, from ${d.from?.name} to ${d.to?.name}.`;
    return html`<article class="jv-route" aria-label="${said}">
      <p class="jv-route__hero"><span class="jv-num">${d.km}</span> km <span class="jv-route__dot" aria-hidden="true">·</span> <span class="jv-num">${timeWords(Number(d.minutes) || 0)}</span></p>
      <p class="jv-route__ends"><span>${d.from?.name}</span><span aria-hidden="true">→</span><b>${d.to?.name}</b></p>
      <svg class="jv-route__map" viewBox="-60 -60 1120 1120" role="img" aria-label="The line of the route, north at the top" preserveAspectRatio="xMidYMid meet">
        <path class="jv-route__glow" d="${path}"/><path class="jv-route__line" d="${path}"/>
        <circle class="jv-route__start" cx="${start[0]}" cy="${start[1]}" r="16"/><circle class="jv-route__end" cx="${end[0]}" cy="${end[1]}" r="18"/>
      </svg>
      <p class="jv-route__foot"><span class="jv-kicker">${MODE[d.mode] || MODE.drive} // north up</span>
        ${mapsLink(d.link) ? html`<button type="button" class="jv-btn jv-btn--small" data-open="${d.link}" data-key="map">Open the map<span class="jv-sr"> in your browser</span></button>` : ""}</p>
    </article>`;
  }
}
RouteWindow.define("jv-route");

registerWindowKind("route", {
  content: (win) => el("jv-route", { win }),
  kicker: (win) => ({ heading: "Route", status: MODE[win.data?.mode] || MODE.drive }),
  size: "2x2",
});

export const SAMPLE_ROUTE = { id: "w-route-demo", type: "route", title: "To Wanuskewin", size: "2x2", data: {
  from: { name: "University of Saskatchewan, Saskatoon" }, to: { name: "Wanuskewin Heritage Park" }, mode: "drive", km: 17.4, minutes: 19,
  line: [[120, 980], [150, 900], [140, 820], [200, 740], [260, 700], [300, 610], [290, 520], [360, 430], [450, 380], [520, 300], [600, 250], [700, 140], [790, 90], [880, 20]],
  link: "https://www.google.com/maps/dir/?api=1&origin=52.13,-106.63&destination=52.22,-106.59&travelmode=driving" } };
registerGallery("route", [{ label: "A route", build: () => el("jv-route", { win: SAMPLE_ROUTE }) }], { about: "The way between two places: distance, time and the line of the route." });
