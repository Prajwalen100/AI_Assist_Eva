/**
 * What a result looks like to the browser.
 *
 * One query, shaped once, so every screen that shows a mark shows the same
 * mark. Two things here are derived rather than stored, deliberately:
 *
 *   the verdict, so that a teacher's amendment moves the tick or the cross
 *   with it - a mark changed to full that still showed a cross would be worse
 *   than showing nothing;
 *
 *   which language the feedback is read in, from the student's own words
 *   rather than a stored flag that could drift. Telling someone who answered
 *   in English why they lost marks, in Hindi, is worse than no feedback.
 */

const DEVANAGARI = /[ऀ-ॿ]/;
const LETTER = /\p{L}/u;

/**
 * Whether this answer is mostly Devanagari. "Mostly", not "contains any": an
 * English answer citing one Hindi term is an English answer.
 */
export function wroteInHindi(text) {
  const letters = [...String(text)].filter((character) => LETTER.test(character));
  if (!letters.length) return true; // Nothing to go on; Hindi is the house default.
  const devanagari = letters.filter((character) => DEVANAGARI.test(character)).length;
  return devanagari * 2 >= letters.length;
}

/**
 * Correct / partly correct / incorrect, from the mark.
 *
 * "Unanswered" is checked BEFORE the mark, because both score zero and they
 * are not the same thing. A cross against a question the student never
 * reached claims they got it wrong, which is a different and unfair claim -
 * and it is exactly the conflation this platform exists to avoid.
 */
export function verdictOf(row) {
  if (row.awarded_marks === null) return "pending";
  if (row.status === "failed") return "error";
  if (!row.is_attempted) return "unanswered";

  const maximum = Number(row.maximum_marks);
  if (maximum <= 0) return "pending";
  const ratio = Number(row.awarded_marks) / maximum;
  if (Number(row.awarded_marks) <= 0) return "incorrect";
  if (ratio >= 0.9) return "correct";
  if (ratio >= 0.35) return "partial";
  return "incorrect";
}

/** The full result for one run: the summary, the warnings, every question. */
export async function result(tx, runId) {
  const [run] = await tx`select * from runs where id = ${runId}`;
  if (!run) return null;

  const rows = await tx`
    select
      q.id as question_id, q.number, q.text, q.maximum_marks::float as maximum_marks,
      q.answer_text, q.is_attempted,
      e.id as evaluation_id, e.awarded_marks::float as awarded_marks, e.status,
      e.feedback_hindi, e.feedback_english, e.confidence, e.needs_review,
      e.review_reason, e.source, e.points
    from questions q
      left join evaluations e on e.question_id = q.id and e.is_current
    where q.run_id = ${runId}
    order by q.display_order
  `;

  let awarded = 0;
  let flagged = 0;
  const questions = rows.map((row) => {
    if (row.awarded_marks !== null) awarded += row.awarded_marks;
    if (row.needs_review) flagged += 1;
    const hindi = (row.feedback_hindi ?? "").trim();
    const english = (row.feedback_english ?? "").trim();
    return {
      question_id: row.question_id,
      question_number: row.number,
      question_text: row.text,
      maximum_marks: row.maximum_marks,
      answer_id: row.question_id, // One answer per question in this mode.
      answer_text: row.answer_text,
      awarded_marks: row.awarded_marks,
      verdict: verdictOf(row),
      feedback: wroteInHindi(row.answer_text) ? hindi || english : english || hindi,
      feedback_hindi: hindi,
      feedback_english: english,
      confidence: row.confidence,
      needs_teacher_review: Boolean(row.needs_review),
      review_reason: row.review_reason ?? "",
      amended_by_teacher: row.source === "teacher",
      points: row.points ?? [],
    };
  });

  const maximum = Number(run.maximum_marks);
  return {
    run_id: run.id,
    title: run.title,
    created_at: run.created_at,
    status: run.status,
    total_awarded: Math.round(awarded * 100) / 100,
    total_maximum: maximum,
    percentage: maximum ? Math.round((awarded / maximum) * 1000) / 10 : 0,
    needs_review: flagged,
    approved: run.status === "approved",
    warnings: run.warnings ?? [],
    questions,
  };
}

/** Everything this college has marked, newest first. */
export async function history(tx, collegeId, page, pageSize) {
  const rows = await tx`
    select
      r.id as run_id, r.title, r.created_at, r.status,
      r.maximum_marks::float as total_maximum,
      count(q.id)::int as question_count,
      coalesce(sum(e.awarded_marks), 0)::float as total_awarded,
      count(e.id) filter (where e.needs_review)::int as needs_review,
      count(*) over ()::int as total
    from runs r
      left join questions q on q.run_id = r.id
      left join evaluations e on e.question_id = q.id and e.is_current
    where r.college_id = ${collegeId}
    group by r.id
    order by r.created_at desc
    limit ${pageSize} offset ${(page - 1) * pageSize}
  `;

  return {
    items: rows.map(({ total, ...row }) => ({ ...row, approved: row.status === "approved" })),
    total: rows[0]?.total ?? 0,
    page,
    page_size: pageSize,
  };
}
