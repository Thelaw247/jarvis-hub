// The start-up sequence (v0.49.0, his ask of 13 Dec after Huw's Rose): when the hub opens, under a second of
// status lines, then the orb. Every line is a real fact read from the state the hub has just loaded: nothing is
// made up to look busy (HUB_TRUST: nothing on this screen is decoration pretending to be information).
//   JARVIS HUB 0.49.0
//   CORE ......... CONNECTED
//   MICROPHONE ... ON
//   LIFE MAP ..... 33 BRANCHES
//   TODAY ........ NEXT: REVIEW GE 122 LECTURE 21, 4:00 PM
//   WAITING ...... 1 FOR YOUR YES
//   READY
// It lies over the hub and takes no clicks or keys (everything under it works from the first moment: feedback
// stays under 100 ms). Lines appear one at a time; then the whole thing fades once. Not shown when motion is
// reduced or off, on the strip or a phone, on the Stage window, or when he turned it off in Controls.
import { html } from "./dom.js";
import { registerScene } from "./scenes.js";

const STEP_MS = 70, HOLD_MS = 220, FADE_MS = 260;   // v0.50.1: under a second in all (was about 1.8 s)
const row = (name, value) => `${name} ${".".repeat(Math.max(3, 14 - name.length))} ${value}`;

/** The lines for a state. Pure (tests use it). */
export function startUpLines(s, version = "") {
  const pending = (s.approvals || []).filter((a) => a.status === "pending").length;
  const running = (s.tasks || []).filter((t) => t.state === "running").length;
  const next = s.now_card?.next_up;
  const lines = [`JARVIS HUB${version ? " " + version : ""}`];
  lines.push(row("CORE", s.mode === "demo" || s.demo ? "DEMO DAY" : s.orb?.state === "offline" || s.ui?.online === false ? "NOT ANSWERING" : "CONNECTED"));
  lines.push(row("MICROPHONE", s.settings?.muted ? "OFF" : "ON"));
  if ((s.branches || []).length) lines.push(row("LIFE MAP", `${s.branches.length} BRANCHES`));
  if (next?.title) lines.push(row("TODAY", `NEXT: ${String(next.title).toUpperCase().slice(0, 48)}${next.when ? ", " + String(next.when).toUpperCase() : ""}`));
  if (running) lines.push(row("WORKING", `${running} TASK${running > 1 ? "S" : ""} RUNNING`));
  if (pending) lines.push(row("WAITING", `${pending} FOR YOUR YES`));
  lines.push("READY");
  return lines;
}

/** Whether to show it at all. Pure. */
export function wantsStartUp({ settings, size, still, stage, scene, woke }) {
  if (scene) return scene === "startup";
  if (woke) return false;   // v0.50.1: opened by "hey Jarvis": he is waiting to talk, so straight to the orb
  return settings?.startup !== false && !still && !stage && !["phone", "strip"].includes(size);
}

export function startUp(s, { version = "", root = document.documentElement, step = STEP_MS } = {}) {
  const lines = startUpLines(s, version);
  const box = document.createElement("div");
  box.className = "jv-startup";
  box.setAttribute("aria-hidden", "true");   // the status line and the orb say the same to a screen reader
  box.innerHTML = String(html`<pre class="jv-startup__lines">${lines.map((l) => html`<span hidden>${l}\n</span>`)}</pre>`);
  document.body.append(box);
  root.dataset.startup = "";
  const spans = [...box.querySelectorAll("span")];
  spans.forEach((span, i) => setTimeout(() => { span.hidden = false; }, i * step));
  const done = spans.length * step + HOLD_MS;
  setTimeout(() => { box.dataset.out = ""; delete root.dataset.startup; }, done);
  setTimeout(() => box.remove(), done + FADE_MS + 60);
  return done + FADE_MS;
}

registerScene("startup", { path: "/now", about: "The start-up sequence over the hub: real status lines, then the orb (add &motion=full)" });
