// The desk display (v0.49.0, his ask of 13 Dec after Huw's desk display that mirrors Rose): a small second screen
// that mirrors Jarvis at a glance. Open the hub at #/desk on Laptop B, a tablet, or a phone on a stand.
//   the orb (the same states and colours as the hub's)   ·   the time   ·   his word ("Listening", "Thinking")
//   one big word when something needs him: ALERT (Jarvis's own trouble or a critical thing), YES? (waits for his yes)
//   the background work under it: what a running task is doing right now, and how long it has run
// Read from the same store as everything else (stripView: one source for the words). The orb here follows the
// hub's motion rules; the big word never flashes: it is there for as long as the thing is.
import "../../components/clock/clock.js";
import { css, html } from "../../core/dom.js";
import { showOrb } from "../../core/orbview.js";
import { registerScene } from "../../core/scenes.js";
import { store } from "../../core/store.js";
import { elapsed } from "../../components/agent-task/agent-task.js";
import { stripView } from "../strip/strip.js";

css(import.meta.url);

/** What the desk shows, worked out from the store. Pure, so it can be tested without drawing. */
export function deskView(s = store.state) {
  const v = stripView(s);
  const pending = (s.approvals || []).filter((a) => a.status === "pending");
  const running = (s.tasks || []).filter((t) => t.state === "running");
  const big = v.alert === "crit" || v.critical ? "ALERT" : pending.length || v.alert === "warn" ? "YES?" : "";
  const why = v.critical ? v.critical.title : pending.length ? pending[0].title + (pending.length > 1 ? ` and ${pending.length - 1} more` : "") : v.alert ? v.word : "";
  const task = running[0] || null;
  return { state: v.state, alert: v.alert, word: v.word, big, why, game: v.game && !v.critical,
           work: task ? { goal: task.goal, step: task.step?.label || "Starting", time: elapsed(task), more: running.length - 1 } : null,
           next: s.now_card?.next_up || null };
}

class DeskView extends HTMLElement {
  connectedCallback() {
    document.documentElement.dataset.bare = "desk";
    this.innerHTML = `<section class="jv-desk" aria-label="Jarvis, at a glance"><jv-orb class="jv-desk__orb" state="idle"></jv-orb><div class="jv-desk__body"></div></section>`;
    this.orb = this.querySelector("jv-orb");
    this.body = this.querySelector(".jv-desk__body");
    this.sig = "";
    this.stop = store.watch(["orb", "now_card", "settings", "approvals", "presence", "rail", "marks", "tasks", "ui"], (s) => this.draw(s));
    this.tick = setInterval(() => { if ((store.state.tasks || []).some((t) => t.state === "running")) this.draw(store.state); }, 1000);
  }
  disconnectedCallback() { this.stop?.(); clearInterval(this.tick); delete document.documentElement.dataset.bare; }

  draw(s) {
    showOrb(this.orb, s);
    const v = deskView(s), sig = JSON.stringify(v);
    if (sig === this.sig) return;
    this.sig = sig;
    this.firstElementChild.dataset.big = v.big ? (v.big === "ALERT" ? "alert" : "yes") : "";
    this.body.innerHTML = String(v.game ? html`<p class="jv-sr">Hidden while game mode is on.</p>` : html`
      <p class="jv-desk__time"><jv-clock live></jv-clock></p>
      ${v.big ? html`<p class="jv-desk__big" role="status">${v.big}</p><p class="jv-desk__why">${v.why}</p>` : html`<p class="jv-desk__word">${v.word}</p>`}
      ${v.work ? html`<p class="jv-desk__work"><span class="jv-kicker">Working // ${v.work.time}</span><b>${v.work.goal}</b><span>${v.work.step}${v.work.more > 0 ? ` · and ${v.work.more} more` : ""}</span></p>`
        : v.next && !v.big ? html`<p class="jv-desk__work"><span class="jv-kicker">Next</span><b>${v.next.title}</b><span class="jv-num">${v.next.when}</span></p>` : ""}`);
  }
}
customElements.define("jv-view-desk", DeskView);

const D = "2026-11-16";
const calm = (s) => { s.approvals = []; s.rail.slots.yes = { items: [] }; };
registerScene("desk", { path: "/desk", about: "The desk display: orb, time, his word, next up", patch: calm });
registerScene("desk-working", { path: "/desk", about: "The desk display while a research runs", patch: (s) => { calm(s); s.orb = { state: "thinking" };
  s.tasks = [{ id: "task-desk", goal: "Soft-flex park snowboards in Saskatoon", state: "running", started: `${D}T15:38:10`, cost_usd: 0.04, cap_usd: 0.3, files: [], asks: [], transcript: [],
    steps: [{ n: 1, label: "Reading: outtabounds.ca", state: "now" }], step: { n: 1, of: 1, label: "Reading: outtabounds.ca" } }]; } });
registerScene("desk-alert", { path: "/desk", about: "The desk display when Jarvis himself has trouble", patch: (s) => { calm(s); s.orb = { state: "idle", alert: "crit" }; } });
