// The live log (v0.49.0, his ask of 13 Dec after Huw's Rose: "a second screen with a live log of what she's doing"):
// one full screen of plain lines, newest at the bottom, written as things happen. Made for a second screen
// (Laptop B, or the monitor): open the hub at #/log.
//   12:41:07  HEARD    listening
//   12:41:09  THINKS
//   12:41:10  TASK     Soft-flex park boards › Searching: soft flex park snowboards Saskatoon
//   12:41:44  SAID     The Cultivator is the pick.
// One line per hub event, in the order the events arrive. What it shows is what the hub's other parts already show (the orb's state, his caption, each task's steps,
// receipts, windows, approvals), in the order it happened. It is kept in this page's memory only (the last 400
// lines) and never written anywhere: the same rule as the task steps (the screen, never the log on disk).
// Nothing here moves: a new line appears, and the view keeps its place at the bottom unless he has scrolled up.
import { css, html, localIso } from "../../core/dom.js";
import { registerScene } from "../../core/scenes.js";
import { store } from "../../core/store.js";

css(import.meta.url);

const KEEP = 400;
const STATE_LINE = { listening: ["HEARD", "Listening"], thinking: ["THINKS", "Thinking"], speaking: ["SPEAKS", "Speaking"],
                     waiting: ["ASKS", "Waiting for your yes"], muted: ["MUTED", "Microphone off"], offline: ["OFFLINE", "Not connected"],
                     standby: ["RESTS", "Standing by"], idle: ["READY", "Ready"] };
const TASK_END = { done: "finished", failed: "did not finish", stopped: "stopped", undone: "undone" };

export const lines = [];          // { at: "HH:MM:SS", tag, text }
const seen = { orb: "", caption: "", steps: new Map(), ended: new Set(), actions: new Set(), windows: new Set(), asks: new Set() };
const listeners = new Set();

const clock = () => localIso(store.now()).slice(11, 19);
const short = (t, n) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s; };
function add(tag, text) {
  lines.push({ at: clock(), tag, text: short(text, 220) });
  if (lines.length > KEEP) lines.splice(0, lines.length - KEEP);
  listeners.forEach((fn) => fn());
}

/** Turn one hub event into lines, in the order events arrive. Bookkeeping over `seen`; exported for tests. */
export function note(event) {
  const d = event?.data || {};
  switch (event?.type) {
    case "orb.state": {
      if ("level" in d && !d.state) return;
      const state = d.alert ? `alert-${d.alert}` : d.state || "idle";
      if (state === seen.orb) return;
      seen.orb = state;
      if (d.alert) add("ALERT", d.alert === "crit" ? "Something needs you now" : "Something needs a look");
      else if (STATE_LINE[state]) add(...STATE_LINE[state]);
      return;
    }
    case "caption.show":
      if (d.text && d.text !== seen.caption) { seen.caption = d.text; add("SAID", d.text); }
      return;
    case "task.updated": {
      const t = d.task;
      if (!t?.id) return;
      const had = seen.steps.get(t.id) ?? -1, steps = t.steps || [];
      if (had < 0) add("TASK", `Started: ${short(t.goal, 90)}`);
      for (const step of steps.slice(Math.max(0, had))) add("TASK", `${short(t.goal, 40)} › ${step.label}`);
      seen.steps.set(t.id, steps.length);
      if (TASK_END[t.state] && !seen.ended.has(t.id)) {
        seen.ended.add(t.id);
        add("TASK", `${short(t.goal, 60)}: ${TASK_END[t.state]}${t.cost_usd ? ` · $${Number(t.cost_usd).toFixed(2)}` : ""}${t.why ? ` · ${t.why}` : ""}`);
      }
      return;
    }
    case "activity.added":
      if (d.id && !seen.actions.has(d.id)) { seen.actions.add(d.id); add("DID", d.what || "Something"); }
      return;
    case "window.push":
      if (d.id && !seen.windows.has(d.id)) { seen.windows.add(d.id); add("SHOWS", d.title || d.type); }
      return;
    case "window.close":
      seen.windows.delete(d.id);
      return;
    case "approval.pending":
      if (d.id && !seen.asks.has(d.id)) { seen.asks.add(d.id); add("ASKS", d.title); }
      return;
    default:
  }
}

/** Remember what is already there without writing lines. */
function absorb(s) {
  seen.orb = s.orb?.alert ? `alert-${s.orb.alert}` : s.orb?.state || "idle";
  seen.caption = s.caption?.text || "";
  for (const t of s.tasks || []) { seen.steps.set(t.id, (t.steps || []).length); if (TASK_END[t.state]) seen.ended.add(t.id); }
  for (const a of s.actions || []) seen.actions.add(a.id);
  seen.windows = new Set((s.windows || []).map((w) => w.id));
  for (const a of s.approvals || []) seen.asks.add(a.id);
}

let started = false;
/** Start keeping the log (once; from the first time anything asks for it, so opening the view later has history). */
export function keep() {
  if (started) return;
  started = true;
  absorb(store.state);
  store.subscribe((state, keys) => { if (keys.size >= 8) absorb(state); });   // the whole state arriving (page load, reconnect) is not news
  store.onEvent((event) => note(event));
}
keep();

class LogView extends HTMLElement {
  connectedCallback() {
    document.documentElement.dataset.bare = "log";
    this.innerHTML = String(html`<section class="jv-log" aria-label="Live log: what Jarvis is doing">
      <header class="jv-log__head"><span class="jv-kicker">Jarvis // Live log</span><a class="jv-kicker jv-log__back" href="#/now" data-key="back">Back to the hub</a></header>
      <ol class="jv-log__lines" role="log" aria-live="off" tabindex="0"></ol></section>`);
    this.list = this.querySelector(".jv-log__lines");
    this.drawn = 0;
    this.draw = () => {
      const stuck = this.list.scrollHeight - this.list.scrollTop - this.list.clientHeight < 40;   // he is at the bottom
      if (this.drawn > lines.length) { this.list.innerHTML = ""; this.drawn = 0; }
      const fresh = lines.slice(this.drawn);
      this.list.insertAdjacentHTML("beforeend", fresh.map((l) => String(html`<li class="jv-log__line" data-tag="${l.tag}"><time>${l.at}</time><span class="jv-log__tag">${l.tag}</span><span class="jv-log__text">${l.text}</span></li>`)).join(""));
      this.drawn = lines.length;
      while (this.list.children.length > KEEP) this.list.firstElementChild.remove();
      this.list.dataset.empty = lines.length ? "" : "yes";
      if (stuck) this.list.scrollTop = this.list.scrollHeight;
    };
    listeners.add(this.draw);
    this.draw();
    this.list.scrollTop = this.list.scrollHeight;
  }
  disconnectedCallback() { listeners.delete(this.draw); delete document.documentElement.dataset.bare; }
}
customElements.define("jv-view-log", LogView);

registerScene("log", { path: "/log", about: "The live log on a second screen: one line per thing Jarvis hears, thinks, does and says." });
