/**
 * The public page: what this is, why it exists, how it differs, how it works.
 *
 * Every claim here is one the product can be held to. There are no user
 * counts, no accuracy percentages and no customer logos — a marking tool
 * that opens with an unverifiable number has already told you how much to
 * trust the next number it shows you. The figures in "why" are about manual
 * marking and are described as what they are.
 */
import { h } from "../dom.js";

export function homeView({ onSignIn, onHow }) {
  return h(
    "div.page",
    {},
    hero({ onSignIn, onHow }),
    why(),
    different(),
    how(),
    closing({ onSignIn }),
    footer(),
  );
}

/** The product's mark: a script with a tick, and a small plus. */
export function logoMark(size = "") {
  const wrap = h(`div.brand-mark${size ? "." + size : ""}`);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size === "sm" ? "17" : "21");
  svg.setAttribute("height", size === "sm" ? "17" : "21");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.9");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.innerHTML =
    '<path d="M14.5 3H6.5A1.5 1.5 0 0 0 5 4.5v15A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5V9"/>' +
    '<path d="m8.6 12.4 2.3 2.3 4.4-4.6"/>' +
    '<path d="M17.4 3.4v3.2M19 5h-3.2"/>';
  wrap.append(svg);
  return wrap;
}

export const wordmark = () => h("span", {}, "Evalu", h("span.dot", {}, "."));

// ------------------------------------------------------------------- hero

function hero({ onSignIn, onHow }) {
  return h(
    "section.hero",
    {},
    h(
      "div.fade",
      {},
      h("span.badge", {}, h("span.live"), "हिन्दी और English — both marked the same way"),
      h("h1.display", {},
        "Mark a paper",
        h("br"), "in minutes,",
        h("br"),
        h("span.accent", {}, "not evenings.")),
      h("p.lead", {},
        "Upload a question paper and a student’s script — or one file with both. The AI reads ",
        "the handwriting, marks each answer against its question, and shows you the exact words ",
        "it credited. You change what’s wrong and approve."),
      h("div.cta-row", {},
        h("button.btn.lg", { onclick: onSignIn }, "Start marking"),
        h("button.btn.ghost.lg", { onclick: onHow }, "See how it works")),
    ),
    h("div.fade", {}, preview()),
  );
}

/** A worked example. The shape is the real output; the marks are a sample. */
function preview() {
  const row = (number, verdict, label, marks, quote) =>
    h("div.preview-row", {},
      h("div.line", {},
        h("span.qno", {}, number),
        h("span.pill", { class: verdict }, label),
        h("span.score.nums", {}, marks)),
      h("div.quote", {}, quote));

  return h(
    "div.preview",
    {},
    h("div.preview-head", {},
      h("h3", {}, "Sociology mid-term"),
      h("span.preview-score.nums", {}, "16", h("span", {}, " / 25"))),
    row("Q1", "correct", "Correct", "10 / 10", "समाजीकरण वह प्रक्रिया है जिसके द्वारा…"),
    row("Q2", "partial", "Partly correct", "6 / 10", "Reference group is a group one compares…"),
    row("Q3", "incorrect", "Incorrect", "0 / 5", "उत्तर अप्रासंगिक है।"),
    h("button.btn.block", { disabled: true, tabindex: "-1", "aria-hidden": "true" }, "Approve these marks"),
  );
}

// -------------------------------------------------------------------- why

function why() {
  const stats = [
    ["4–6 hrs", "per batch of scripts", "Marking a cohort by hand is an evening's work, repeated every assessment."],
    ["Drifts", "between the 1st and the 50th", "The same answer scores differently at 9pm than it did at 2pm. Nobody intends it; everybody does it."],
    ["Thin", "feedback per student", "A number and a tick is what time allows. The student learns their mark, not their gap."],
  ];
  return h(
    "section.section",
    { id: "why" },
    h("span.eyebrow-label", {}, "Why AI-assisted evaluation"),
    h("h2.h2.wide", {},
      "The problem isn’t that teachers mark badly. ",
      h("span.soft", {}, "It’s that marking doesn’t scale.")),
    h("div.cards", {},
      stats.map(([figure, label, body]) =>
        h("div.card", {},
          h("div.stat-figure", {}, figure),
          h("span.stat-label", {}, label),
          h("p", {}, body)))),
  );
}

// -------------------------------------------------------------- different

function different() {
  const items = [
    ["It shows its working",
      "Every mark lists the points the answer had to make and quotes the exact words that earned each one. A point with nothing to quote is not credited — the schema refuses it."],
    ["It cannot overrule you",
      "The AI proposes. Nothing is final until a teacher presses Approve. Change any mark and the AI's original stays on record, so you can always see what it said first."],
    ["It never guesses at a student's cost",
      "Unreadable handwriting is flagged, never marked down. An unanswered question is marked “no answer found”, not “wrong”. Those are different claims and we keep them different."],
    ["Hindi and English, equally",
      "हिन्दी, English, or both in one answer. A student writing in Hindi who uses English technical terms is using the subject's vocabulary — it's credited, not penalised."],
    ["It learns your standard",
      "Your corrections are summarised into the next paper's prompt, and the screen reports whether agreement is actually improving — including when it is not."],
    ["Your paper is never overwritten",
      "The file you upload is stored once and never modified. Every mark can be checked against the original scan."],
  ];
  return h(
    "section.section",
    { id: "different", style: "padding-inline:0" },
    h("div.panel", {},
      h("span.eyebrow-label", {}, "How this is different"),
      h("h2.h2.wide", {},
        "Most tools ask you to trust a number. ",
        h("span.soft", {}, "This one shows you the evidence.")),
      h("div.cards", {},
        items.map(([title, body]) =>
          h("div.card", {}, h("h3", {}, title), h("p", {}, body))))),
  );
}

// -------------------------------------------------------------------- how

function how() {
  const steps = [
    ["Upload", "A question paper and a script, or one PDF holding both. Hindi, English, handwritten or printed."],
    ["Watch it read", "Pages are read in batches with a live progress bar — “reading pages 7–9 of 58”, then “marked question 4”. A long booklet is watchable, not a blank screen."],
    ["Review the evidence", "Each answer gets a verdict, a mark, the feedback, and the quoted spans behind it. Click any mark to change it."],
    ["Approve", "One button. Until you press it, nothing is final — and after it, the marks are locked and recorded with your name."],
  ];
  return h(
    "section.section",
    { id: "how" },
    h("span.eyebrow-label", {}, "How it works"),
    h("h2.h2", {}, "Four steps. No setup."),
    h("p.section-sub", {},
      "No rubric authoring, no department configuration, no student registry. Upload and go."),
    h("div.cards.two", {},
      steps.map(([title, body], index) =>
        h("div.card.step-card", {},
          h("span.step-no", {}, String(index + 1).padStart(2, "0")),
          h("h3", {}, title),
          h("p", {}, body)))),
  );
}

function closing({ onSignIn }) {
  return h(
    "section.section",
    { style: "padding-block:0 90px" },
    h("div.closing", {},
      h("div", { style: "display:flex;justify-content:center" }, logoMark()),
      h("h2.h2", { style: "max-width:22ch" }, "Mark your next paper tonight."),
      h("p.section-sub", {},
        "Sign in, upload, approve. The marks are yours either way — the AI just gets you to them faster."),
      h("button.btn.lg", { onclick: onSignIn }, "Sign in")),
  );
}

function footer() {
  return h("footer.foot", {},
    h("span.brand", {}, logoMark("sm"), wordmark()),
    h("span", {}, "AI assists. The teacher decides. Hindi and English."));
}
