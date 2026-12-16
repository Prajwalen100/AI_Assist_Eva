/**
 * Learning from the teacher's own corrections.
 *
 * WHAT THIS IS, AND IS NOT. Nothing is fine-tuned here. No weights change,
 * and the provider offers no training API; saying otherwise would be a lie
 * that showed up the first time somebody checked. What it does is narrower
 * and real: every time a teacher changes a mark, that is a labelled example
 * of this examiner's standard, and those examples are put in front of the
 * model on the next paper. In-context learning, from data already recorded.
 *
 * WHY THE DATA IS ALREADY HERE. An amendment never overwrites: it writes a
 * new evaluation with `source = 'teacher'` and `supersedes_id` pointing at
 * the AI's row. Every correction is therefore a (what the AI said, what the
 * teacher said) pair with the question attached.
 *
 * WHY IT MEASURES ITSELF. A feedback loop nobody can check is a loop that can
 * quietly get worse, so the trend compares the error on the oldest
 * corrections against the newest and reports the result either way. If
 * agreement has not improved, the screen says so.
 */

/** Corrections shown to the model. Enough to convey a standard, few enough to
 *  leave the prompt mostly about the answer being marked. */
const EXAMPLES_IN_PROMPT = 6;

/** Below this there is no pattern, only noise. */
const MIN_CORRECTIONS = 4;

/** A correction smaller than this is rounding, not disagreement. */
const MATERIAL_DIFFERENCE = 0.5;

const mean = (values) => values.reduce((total, value) => total + value, 0) / values.length;

/** Teacher amendments, newest first, each paired with what the AI proposed. */
async function corrections(tx, collegeId, limit = 60) {
  const rows = await tx`
    select
      q.text                      as question_text,
      q.maximum_marks::float      as maximum_marks,
      left(q.answer_text, 400)    as answer_excerpt,
      ai.awarded_marks::float     as ai_marks,
      teacher.awarded_marks::float as teacher_marks
    from evaluations teacher
      join evaluations ai on ai.id = teacher.supersedes_id
      join questions q on q.id = teacher.question_id
    where teacher.college_id = ${collegeId}
      and teacher.source = 'teacher'
      and abs(ai.awarded_marks - teacher.awarded_marks) >= ${MATERIAL_DIFFERENCE}
    order by teacher.created_at desc
    limit ${limit}
  `;
  return rows.map((row) => ({
    ...row,
    /** Positive means the AI was generous. As a fraction, so 10s and 2s compare. */
    delta: row.maximum_marks ? (row.ai_marks - row.teacher_marks) / row.maximum_marks : 0,
  }));
}

/** Is the gap between the AI and this teacher actually narrowing? */
function trend(found) {
  if (found.length < MIN_CORRECTIONS * 2) {
    return {
      measurable: false,
      corrections: found.length,
      note: `Needs about ${MIN_CORRECTIONS * 2} corrections before a trend means anything.`,
    };
  }

  // Newest first, so the first half is the recent half.
  const half = Math.floor(found.length / 2);
  const error = (group) => mean(group.map((c) => Math.abs(c.delta)));
  const before = error(found.slice(half));
  const now = error(found.slice(0, half));
  const change = before - now;

  return {
    measurable: true,
    corrections: found.length,
    // Per 10 marks, which is how a teacher thinks about it.
    error_before_per_10: Math.round(before * 100) / 10,
    error_now_per_10: Math.round(now * 100) / 10,
    improved: change > 0.01,
    note:
      change > 0.01
        ? `Agreement has improved: the AI is now about ${Math.round(change * 100) / 10} marks ` +
          "per 10 closer to your marking."
        : "No clear change yet. More corrections will tell.",
  };
}

/**
 * The guidance appended to the grading prompt, or null if it is too early.
 *
 * Two parts, because they teach different things: one bias figure corrects
 * the overall level, and worked examples convey a standard that no number
 * can.
 */
export async function note(tx, collegeId) {
  const found = await corrections(tx, collegeId);
  if (found.length < MIN_CORRECTIONS) return null;

  const bias = mean(found.map((c) => c.delta)) * 10;
  const direction =
    bias > 0.3
      ? `You have been running about ${Math.abs(bias).toFixed(1)} marks per 10 MORE GENEROUS than ` +
        "this examiner. Award less where a point is only partly made."
      : bias < -0.3
        ? `You have been running about ${Math.abs(bias).toFixed(1)} marks per 10 HARSHER than this ` +
          "examiner. Give credit where a point is made in the student's own words."
        : "Your overall level matches this examiner closely. Keep it.";

  const examples = found.slice(0, EXAMPLES_IN_PROMPT).map((c) => {
    const excerpt = c.answer_excerpt.slice(0, 180).replace(/\n/g, " ");
    return (
      `- Q: "${c.question_text.slice(0, 110)}" (out of ${c.maximum_marks})\n` +
      `  Answer: "${excerpt}"\n` +
      `  You gave ${c.ai_marks}; they gave ${c.teacher_marks}.`
    );
  });

  return [
    "",
    "CALIBRATION - HOW THIS EXAMINER MARKS",
    "",
    `Based on ${found.length} marks this teacher has corrected.`,
    direction,
    "",
    "Worked examples of their standard (your mark -> their mark):",
    ...examples,
    "",
    "Apply this standard. It is the examiner's judgement, not a hint - but it does not override " +
      "the evidence: never credit a point the answer in front of you does not make.",
  ].join("\n");
}

/** What the UI shows about the loop. */
export async function status(tx, collegeId) {
  const found = await corrections(tx, collegeId);
  const bias = found.length ? mean(found.map((c) => c.delta)) * 10 : 0;
  return {
    corrections: found.length,
    active: found.length >= MIN_CORRECTIONS,
    needed: Math.max(0, MIN_CORRECTIONS - found.length),
    bias_per_10: Math.round(bias * 100) / 100,
    trend: trend(found),
  };
}
