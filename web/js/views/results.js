/**
 * The marks, and the gate.
 *
 * Everything the model decided is shown with the words from the student's own
 * answer that earned it, so a teacher can check a mark rather than trust it.
 * Any mark can be changed until the result is approved; after that it is
 * closed, because a mark that can move after a student has seen it is not a
 * result.
 */
import { api } from "../api.js";
import { ICONS, h, icon, mount } from "../dom.js";

const VERDICTS = {
  correct: ["Correct", "✓"],
  partial: ["Partly correct", "~"],
  incorrect: ["Incorrect", "✕"],
  unanswered: ["No answer found", "—"],
  error: ["Could not mark", "!"],
  pending: ["Pending", "·"],
};

export function resultsView(initial, { onAnother, onHistory }) {
  const root = h("div.stack.fade");
  render(initial);

  function render(result) {
    const approve = h(
      "button.btn",
      {
        disabled: !result.questions.length,
        onclick: async () => {
          approve.disabled = true;
          mount(approve, h("span.spinner"), "Approving…");
          try {
            render(await api.approve(result.run_id));
          } catch (caught) {
            mount(problem, h("div.note.bad", {}, caught.message));
            approve.disabled = false;
            mount(approve, icon(ICONS.check), "Approve these marks");
          }
        },
      },
      icon(ICONS.check),
      "Approve these marks",
    );
    const problem = h("div");

    mount(
      root,
      h("div.spread", {},
        h("div", {},
          h("h1", {}, result.title),
          h("p.muted.small", { style: "margin-top:4px" }, [
            `${result.questions.length} question${result.questions.length === 1 ? "" : "s"} marked`,
            result.needs_review ? ` · ${result.needs_review} to check` : "",
          ].join("")),
        ),
        h("div.score.nums", {},
          h("strong", {}, String(result.total_awarded), h("span", {}, ` / ${result.total_maximum}`)),
          h("span.muted.small", {}, `${result.percentage}%`)),
      ),

      result.warnings.length
        ? h("div.note.warn", {},
            h("div", {},
              h("strong", {}, "Worth knowing"),
              h("ul", {}, result.warnings.map((warning) => h("li", {}, warning)))))
        : null,

      result.approved
        ? h("div.note.good", {},
            h("div", {},
              h("strong", {}, "Approved. "),
              "These marks are final; they were checked and approved by a teacher."))
        : h("div.note.info", {},
            h("div", {},
              h("strong", {}, "These marks are not final yet. "),
              "Change anything that is wrong, then approve.")),

      h("div.stack", {},
        result.questions.map((question) =>
          questionCard(question, { locked: result.approved, onUpdated: render }))),

      problem,

      h("div.row", {},
        result.approved ? null : approve,
        h("button.btn.ghost", { onclick: onAnother }, "Evaluate another"),
        onHistory ? h("button.btn.link", { onclick: onHistory }, "See all evaluations") : null),
    );
  }

  return root;
}

function questionCard(question, { locked, onUpdated }) {
  const [verdictLabel, mark] = VERDICTS[question.verdict] ?? VERDICTS.pending;

  /** The feedback the API did not pick, so a teacher can read either. */
  const other =
    question.feedback === question.feedback_hindi ? question.feedback_english : question.feedback_hindi;

  const marksArea = h("div");
  renderMarks();

  function renderMarks() {
    if (locked || question.awarded_marks === null) {
      mount(marksArea,
        h("div.marks", {},
          h("strong", {}, question.awarded_marks ?? "–"),
          h("span.muted", {}, `/ ${question.maximum_marks}`)));
      return;
    }

    const show = () =>
      mount(marksArea,
        h("div.row", { style: "gap:8px" },
          h("div.marks", {},
            h("strong", {}, String(question.awarded_marks)),
            h("span.muted", {}, `/ ${question.maximum_marks}`)),
          h("button.btn.link", { onclick: edit }, "Change")));

    const edit = () => {
      const input = h("input", {
        type: "number", step: "0.5", min: "0", max: String(question.maximum_marks),
        value: String(question.awarded_marks ?? 0),
      });
      const error = h("div");
      const save = h("button.btn", { style: "padding:8px 14px" }, "Save");

      save.onclick = async () => {
        const marks = Number(input.value);
        if (!Number.isFinite(marks) || marks < 0 || marks > question.maximum_marks) {
          mount(error, h("p.small", { style: "color:var(--bad-700)" },
            `Enter a number between 0 and ${question.maximum_marks}.`));
          return;
        }
        save.disabled = true;
        try {
          onUpdated(await api.amend(question.question_id, marks));
        } catch (caught) {
          mount(error, h("p.small", { style: "color:var(--bad-700)" }, caught.message));
          save.disabled = false;
        }
      };

      mount(marksArea,
        h("div.stack", { style: "gap:6px; align-items:flex-end" },
          h("div.marks-edit", {}, input,
            h("span.muted.small", {}, `/ ${question.maximum_marks}`), save,
            h("button.btn.link", { onclick: show }, "Cancel")),
          error));
      input.focus();
      input.select();
    };

    show();
  }

  const credited = question.points.filter((point) => point.credited).length;

  return h(
    "div.card.question",
    {},
    h("header", {},
      h("div", {},
        h("div.qno", {}, `QUESTION ${question.question_number}`),
        h("h3", {}, question.question_text)),
      marksArea),

    h("div.row", { style: "gap:8px; margin-top:10px" },
      h("span.pill", { class: question.verdict }, `${mark} ${verdictLabel}`),
      question.amended_by_teacher ? h("span.pill.teacher", {}, "You changed this") : null,
      question.needs_teacher_review ? h("span.pill.flag", {}, "Check this one") : null,
      typeof question.confidence === "number"
        ? h("span.muted.small", {}, `${Math.round(question.confidence * 100)}% confident`)
        : null),

    question.review_reason
      ? h("p.small.muted", { style: "margin-top:8px" }, question.review_reason)
      : null,

    question.feedback ? h("p", { style: "margin-top:12px" }, question.feedback) : null,

    question.answer_text
      ? h("div.answer", {}, question.answer_text)
      : h("p.small.muted", { style: "margin-top:12px" }, "No answer was transcribed for this question."),

    question.points.length
      ? h("details.working", {},
          h("summary", {}, `What it looked for · ${credited} of ${question.points.length} credited`),
          h("ul.points", {}, question.points.map((point) =>
            h("li", {},
              h("span.tick", { class: point.credited ? "yes" : "no" }, point.credited ? "✓" : "✕"),
              h("div", {}, point.point,
                point.evidence
                  ? h("em.evidence", {}, `“${point.evidence}”`)
                  : null)))))
      : null,

    other
      ? h("details.working", {}, h("summary", {}, "Feedback in the other language"),
          h("p.small", { style: "margin-top:8px" }, other))
      : null,
  );
}
