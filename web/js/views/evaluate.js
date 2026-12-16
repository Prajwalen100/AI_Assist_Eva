/**
 * Upload a paper and a script - or one file holding both - and watch it being
 * marked.
 *
 * The run is driven one step at a time: the server does a batch of pages or a
 * single question per call, and this loop keeps asking for the next unit and
 * handing what comes back to the panel in working.js. That is what makes a
 * 58-page booklet watchable instead of a blank screen that may or may not
 * still be alive.
 */
import { api } from "../api.js";
import { ICONS, h, icon, mount } from "../dom.js";
import { workingPanel } from "./working.js";

export function evaluateView(showResult) {
  const state = { combined: true, answers: null, questions: null };
  let controller = null;
  let working = null;

  const questionField = h("div");
  const answerField = h("div");
  const status = h("div");
  const action = h("div");

  function render() {
    mount(
      questionField,
      state.combined
        ? null
        : fileField({
            label: "Question paper",
            hint: "The printed paper. PDF, JPG or PNG.",
            file: state.questions,
            onPick: (file) => {
              state.questions = file;
              render();
            },
          }),
    );
    mount(
      answerField,
      fileField({
        label: state.combined ? "Question paper and answers" : "Answer sheet",
        hint: state.combined
          ? "One file containing the questions and the student's answers."
          : "The student's handwritten script.",
        file: state.answers,
        onPick: (file) => {
          state.answers = file;
          render();
        },
      }),
    );

    const ready = Boolean(state.answers) && (state.combined || state.questions);
    mount(
      action,
      h("button.btn.block", { disabled: !ready, onclick: run }, icon(ICONS.spark), "Evaluate"),
    );
    for (const button of modes.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button.dataset.combined === String(state.combined)));
    }
  }

  const modes = h(
    "div.segmented",
    {},
    modeButton(true, "One file", "Questions and answers together"),
    modeButton(false, "Two files", "Question paper, then the script"),
  );

  function modeButton(combined, title, detail) {
    return h(
      "button",
      {
        type: "button",
        "data-combined": String(combined),
        onclick: () => {
          state.combined = combined;
          render();
        },
      },
      h("strong", {}, title),
      h("small", {}, detail),
    );
  }

  const title = h("input", { type: "text", placeholder: "Sociology mid-term — Rahul Verma" });

  async function run() {
    controller = new AbortController();
    const { signal } = controller;

    working = workingPanel({ onStop: cancel });
    mount(action);
    mount(status, working.node);

    try {
      let progress = await api.start({
        answerSheet: state.answers,
        questionPaper: state.questions,
        combined: state.combined,
        title: title.value.trim() || undefined,
        signal,
      });

      // Bounded, so a server that never reports `done` cannot spin forever.
      for (let guard = 0; guard < 500 && !progress.done; guard += 1) {
        if (signal.aborted) return;
        progress = await api.step(progress.run_id, signal);
        working.update(progress);
      }

      working.done();
      const result = await api.run(progress.run_id);
      // A held beat on 100%, so the panel does not vanish mid-stamp and the
      // last tick is actually seen. Skipped if the fetch already took longer.
      await settle();
      showResult(result);
    } catch (caught) {
      if (caught.name === "AbortError") return;
      mount(status, h("div.note.bad", {}, caught.message));
      render();
    } finally {
      working?.stop();
      working = null;
      controller = null;
    }
  }

  const settle = () => new Promise((resolve) => setTimeout(resolve, 450));

  function cancel() {
    controller?.abort();
    working?.stop();
    working = null;
    controller = null;
    mount(status);
    render();
  }

  const root = h(
    "div.stack.fade",
    {},
    h("div.center", {},
      h("h1", {}, "Evaluate an answer sheet"),
      h("p.muted", { style: "margin-top:6px" },
        "The AI reads the paper and the script, marks each answer against its question, and shows you why."),
    ),
    h("div.card.stack", {}, modes, questionField, answerField,
      h("label.field", {},
        h("span", {}, "Name this evaluation ", h("span.muted", {}, "(optional)")), title),
      status, action),
    learningNote(),
  );

  render();
  return root;
}

/** A file picker that is also a drop target, and is the whole box on touch. */
function fileField({ label, hint, file, onPick }) {
  const input = h("input", {
    type: "file",
    accept: "application/pdf,image/png,image/jpeg",
    style: "display:none",
    onchange: (event) => onPick(event.target.files[0] ?? null),
  });

  const box = file
    ? h(
        "div.drop.filled",
        {},
        h("div.row", { style: "justify-content:center" },
          h("strong", { style: "font-size:14px" }, file.name),
          h("span.muted.small", {}, `${(file.size / 1048576).toFixed(1)} MB`),
          h("button.btn.link", { onclick: () => onPick(null) }, "Remove")),
      )
    : h(
        "button.drop",
        {
          type: "button",
          onclick: () => input.click(),
          ondragover: (event) => {
            event.preventDefault();
            event.currentTarget.classList.add("over");
          },
          ondragleave: (event) => event.currentTarget.classList.remove("over"),
          ondrop: (event) => {
            event.preventDefault();
            onPick(event.dataTransfer.files[0] ?? null);
          },
        },
        h("span", {}, h("strong", { style: "color:var(--brand-600)" }, "Choose a file"), " or drop it here"),
        h("span.muted.small", {}, hint),
      );

  return h("div.field", {}, h("span", {}, label), box, input);
}

/**
 * What the system has learnt from this teacher's corrections.
 *
 * Shown because a loop that silently changes how marking works is a loop
 * nobody can audit. It reports the measurement, including when there is no
 * improvement to report.
 */
function learningNote() {
  const root = h("div");
  api
    .calibration()
    .then((state) => {
      if (!state.corrections) return;
      mount(
        root,
        h(
          "div.note.info",
          {},
          h("div", {},
            h("strong", {}, `Learning from you · ${state.corrections} correction${state.corrections === 1 ? "" : "s"}`),
            h("p.small", { style: "margin-top:2px" },
              state.active
                ? `${state.trend.note} Your corrections are shown to the model when it marks the next paper.`
                : `${state.needed} more correction${state.needed === 1 ? "" : "s"} before your standard is applied to new papers.`),
          ),
        ),
      );
    })
    .catch(() => {});
  return root;
}
