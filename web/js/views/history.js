/** Everything this college has marked, newest first. */
import { api } from "../api.js";
import { h, mount } from "../dom.js";

export function historyView(openRun) {
  const list = h("div.stack");
  const root = h(
    "div.stack.fade",
    {},
    h("div", {}, h("h1", {}, "Evaluations"), h("p.muted.small", {}, "Everything marked here, newest first.")),
    list,
  );

  mount(list, h("p.muted.small", {}, "Loading…"));
  api
    .runs()
    .then(({ items }) => {
      if (!items.length) {
        mount(list, h("div.card.center.muted", {}, "Nothing has been marked yet."));
        return;
      }
      mount(
        list,
        items.map((run) =>
          h(
            "button.history-row",
            { onclick: () => openRun(run.run_id) },
            h("div", {},
              h("strong", {}, run.title),
              h("div.muted.small", {}, [
                new Date(run.created_at).toLocaleDateString(undefined, {
                  day: "numeric", month: "short", year: "numeric",
                }),
                ` · ${run.question_count} question${run.question_count === 1 ? "" : "s"}`,
                run.needs_review ? ` · ${run.needs_review} to check` : "",
              ].join("")),
            ),
            h("div.row", { style: "gap:14px" },
              h("span.nums", {},
                h("strong", {}, String(run.total_awarded)),
                h("span.muted", {}, ` / ${run.total_maximum}`)),
              h("span.pill", { class: run.approved ? "correct" : "pending" },
                run.approved ? "Approved" : "Draft"),
            ),
          ),
        ),
      );
    })
    .catch((caught) => mount(list, h("div.note.bad", {}, caught.message)));

  return root;
}
