/**
 * What there is to look at while a paper is being marked.
 *
 * A booklet can take a couple of minutes, and a bar creeping along a track
 * tells you almost nothing - least of all whether the thing is still alive.
 * So this shows the work itself: a sheet being read line by line while the
 * pages are transcribed, then a tick stamped onto it for each question as it
 * is marked. The movement is the progress, not decoration laid over it.
 *
 * Everything here is also written down in words - the phase, the step, the
 * count, the percentage - because an animation is not an accessible status,
 * and because the global `prefers-reduced-motion` rule in the stylesheet
 * stops all of it for anyone who asked for that.
 */
import { h, mount } from "../dom.js";

/** True of the work, and worth knowing while you wait. */
const TIPS = [
  "Every mark will quote the line it came from.",
  "An unanswered question is flagged, never marked wrong.",
  "You can change any mark before you approve it.",
  "Answers in Hindi get feedback in Hindi.",
  "Anything the AI found hard to read is flagged for you.",
  "Your corrections teach it your standard over time.",
];

const TIP_EVERY = 5000;
const MAX_TICKS = 12; // Past a dozen the sheet is full; the counter carries on.

const raf =
  globalThis.requestAnimationFrame ?? ((fn) => setTimeout(() => fn(Date.now()), 16));

/**
 * @param {{ onStop: () => void }} options
 * @returns {{ node: Node, update: (progress: object) => void, done: () => void,
 *            stop: () => void }}
 */
export function workingPanel({ onStop }) {
  const started = Date.now();
  let phase = "extract";
  let marked = 0;
  let shown = 0; // The percentage on screen, which chases the real one.
  let target = 0;
  let tweening = false;

  // ------------------------------------------------------------- the sheet

  const beam = h("div.beam");
  const lines = h("div.sheet-lines");
  for (let i = 0; i < 7; i += 1) {
    lines.append(
      h("i", { style: `--i:${i};--w:${[92, 76, 88, 64, 95, 71, 83][i]}%` }),
    );
  }
  const ticks = h("div.sheet-ticks");
  const sheet = h("div.sheet", {}, h("div.sheet-page", {}, beam, lines, ticks));

  // ------------------------------------------------------------ the numbers

  const percent = h("div.working-percent", {}, "0%");
  const headline = h("div.working-headline", {}, "Opening the document…");
  const detail = h("div.working-detail", {}, "This usually takes a minute or two.");
  const clock = h("span.working-clock", {}, "0:00");
  const bar = h("div", { style: "width:0%" });

  const stepper = h(
    "ol.stepper",
    {},
    ...["Reading the pages", "Marking the answers", "Ready"].map((name, index) =>
      h("li", { "data-step": index }, h("span.stepper-dot"), h("span", {}, name)),
    ),
  );

  const tip = h("p.working-tip.in", {}, TIPS[0]);

  const node = h(
    "div.working",
    { role: "status", "aria-live": "polite" },
    sheet,
    h(
      "div.working-body",
      {},
      stepper,
      h("div.working-line", {}, percent, h("div", {}, headline, detail)),
      h("div.bar-track", {}, bar),
      h("div.spread.working-foot", {},
        tip,
        h("div.row", { style: "gap:14px" },
          clock,
          h("button.btn.link", { type: "button", onclick: onStop }, "Stop"))),
    ),
  );

  paintPhase();

  // ---------------------------------------------------------------- timers

  let tipAt = 0;
  const tipTimer = setInterval(() => {
    tipAt = (tipAt + 1) % TIPS.length;
    tip.classList.remove("in");
    // Next frame, so the class comes off and goes back on as a transition.
    raf(() => {
      tip.textContent = TIPS[tipAt];
      tip.classList.add("in");
    });
  }, TIP_EVERY);

  const clockTimer = setInterval(() => {
    const seconds = Math.floor((Date.now() - started) / 1000);
    clock.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }, 1000);

  // ---------------------------------------------------------------- drawing

  function paintPhase() {
    node.dataset.phase = phase;
    const reached = phase === "extract" ? 0 : phase === "done" ? 2 : 1;
    for (const item of stepper.children) {
      const index = Number(item.dataset.step);
      item.dataset.state = index < reached ? "done" : index === reached ? "now" : "todo";
    }
  }

  /** Walk the number up rather than snapping it: the jump from 8% to 46% in
   *  one frame reads as a glitch, and the count itself is reassuring. */
  function tween() {
    if (tweening) return;
    tweening = true;
    const walk = () => {
      const gap = target - shown;
      if (Math.abs(gap) < 0.5) {
        shown = target;
        tweening = false;
      } else {
        shown += gap * 0.18;
        raf(walk);
      }
      percent.textContent = `${Math.round(shown)}%`;
    };
    raf(walk);
  }

  function stamp() {
    if (ticks.children.length >= MAX_TICKS) return;
    ticks.append(h("i", { style: `--i:${ticks.children.length}` }));
  }

  return {
    node,

    /** One step's worth of news from the server. */
    update(progress) {
      if (progress.phase === "grade" && phase === "extract") {
        phase = "grade";
        paintPhase();
      }
      // Each grade step is one question marked; the ticks are the count.
      if (progress.phase === "grade" && /^Marked question/.test(progress.label ?? "")) {
        marked += 1;
        stamp();
      }

      target = Math.max(target, Number(progress.percent) || 0);
      bar.style.width = `${target}%`;
      tween();

      headline.textContent =
        progress.label || (phase === "extract" ? "Reading the pages…" : "Marking…");
      detail.textContent =
        phase === "extract"
          ? "Transcribing the questions and the handwriting."
          : marked
            ? `${marked} question${marked === 1 ? "" : "s"} marked so far.`
            : "Weighing each answer against its question.";
    },

    /** The last beat: let the sheet settle before the result replaces it. */
    done() {
      phase = "done";
      paintPhase();
      target = 100;
      bar.style.width = "100%";
      tween();
      headline.textContent = "Marked.";
      detail.textContent = "Opening the result…";
    },

    stop() {
      clearInterval(tipTimer);
      clearInterval(clockTimer);
    },
  };
}
