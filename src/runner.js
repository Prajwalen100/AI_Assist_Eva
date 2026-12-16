/**
 * The run: upload in, marks out.
 *
 * WHY IT IS STEPPED. A 58-page booklet is half an hour of model time. As one
 * request it would hold a connection open with nothing to show and lose
 * everything to a timeout, so the work is cut into units - one batch of pages,
 * or one question - and the browser asks for the next one. Each call is
 * seconds, progress is real, and a run that is interrupted resumes from where
 * it got to because its position lives in the database, not in a process.
 *
 * TWO PHASES.
 *   extract  reads the pages and accumulates questions and answers
 *   grade    marks one question per step, against the question itself
 *
 * There is no teacher-authored rubric in this mode: the model derives the
 * expected points from the question. That is weaker than marking against
 * approved criteria, and it is why every grade carries the words that earned
 * it and why no mark counts until a teacher approves it.
 */
import { randomUUID } from "node:crypto";

import * as calibration from "./calibration.js";
import { callStructured, part, requireConfigured } from "./deepseek.js";
import { config } from "./config.js";
import { AppError, badRequest } from "./errors.js";
import { PAGE_MEDIA_TYPE, pageCount, renderPages } from "./pdf.js";
import { EXTRACT_SYSTEM, EXTRACT_VERSION, GRADE_SYSTEM, GRADE_VERSION, extractMessage, gradeMessage } from "./prompts.js";
import { Extraction, Grade } from "./schemas.js";
import * as storage from "./storage.js";

/**
 * Pages sent to the model in ONE call.
 *
 * Extraction transcribes verbatim, so the reply grows with the input. A whole
 * answer book in a single call overruns any output ceiling and comes back
 * truncated - which is how a 30-page script gets marked on its first few
 * pages. Small batches stay well inside the limit and are merged afterwards.
 */
const PAGES_PER_CALL = 3;

/** Output ceiling per extraction call. Transcription needs far more room
 *  than marking one answer does. */
const EXTRACT_TOKENS_PER_PAGE = 8000;

/** Used only when the paper shows no allocation at all. Stated here so an
 *  invented total is impossible: the model returns null, and this is what
 *  null becomes. */
const DEFAULT_MARKS = 10;

const batchCount = (pages) => (pages ? Math.ceil(pages / PAGES_PER_CALL) : 0);

// ------------------------------------------------------------------- phase 1

/**
 * Accept the upload, store it, and plan the work. Makes no model calls, so it
 * returns at once however long the document is.
 */
export async function start(tx, { user, answers, questions, combined, title }) {
  requireConfigured();

  for (const file of [answers, questions].filter(Boolean)) {
    if (!config.uploads.allowedTypes.has(file.type)) {
      throw badRequest(`${file.name}: only PDF, JPEG and PNG are accepted.`, {
        content_type: file.type,
        allowed: [...config.uploads.allowedTypes],
      });
    }
    if (file.bytes.length > config.uploads.maxBytes) {
      throw badRequest(
        `${file.name} is larger than ${Math.round(config.uploads.maxBytes / 1048576)} MB.`,
      );
    }
  }
  if (!combined && !questions) {
    throw badRequest("Upload a question paper, or choose the one-file option.");
  }

  // Counted before anything is stored, so the progress bar knows its length
  // and an oversized document is refused rather than half-processed.
  const answerPages = await pageCount(answers);
  const questionPages = questions ? await pageCount(questions) : 0;

  const runId = randomUUID();
  const keyFor = (file, label) =>
    `${user.college_id}/${runId}/${label}/${randomUUID().slice(0, 8)}-${file.name.replace(/[^\w.-]/g, "_")}`;

  const answerKey = keyFor(answers, "answers");
  await storage.put(answerKey, answers.bytes, answers.type);

  let questionKey = null;
  if (questions) {
    questionKey = keyFor(questions, "questions");
    await storage.put(questionKey, questions.bytes, questions.type);
  }

  const batches = batchCount(answerPages) + batchCount(questionPages);
  const [run] = await tx`
    insert into runs ${tx({
      id: runId,
      college_id: user.college_id,
      created_by: user.id,
      title: title?.trim() || answers.name,
      status: "extracting",
      combined,
      answer_key: answerKey,
      answer_pages: answerPages,
      question_key: questionKey,
      question_pages: questionPages,
      extract_batches: batches,
      // Grading units are added once the questions are known.
      total_units: batches,
    })}
    returning *
  `;
  return progressOf(run, "Ready");
}

// ------------------------------------------------------------------- phase 2

/** Advance the run by exactly one unit of work. */
export async function step(tx, run, user) {
  if (run.status === "evaluated" || run.status === "approved") {
    return { ...progressOf(run, "Finished"), phase: "done", done: true, percent: 100 };
  }
  if (run.status === "extracting") return extractStep(tx, run);
  return gradeStep(tx, run, user);
}

function progressOf(run, label, phase) {
  const total = run.total_units || 1;
  return {
    run_id: run.id,
    phase: phase ?? (run.status === "extracting" ? "extract" : "grade"),
    label,
    completed: run.completed_units,
    total: run.total_units,
    percent: Math.min(100, Math.round((run.completed_units / total) * 100)),
    done: false,
    warnings: run.warnings ?? [],
  };
}

/**
 * Fold one batch's reading into the running one.
 *
 * Two things matter. A question seen twice - its text repeated on a
 * continuation page - must not become two questions. And an answer that runs
 * across a page break arrives as two fragments under the same number, which
 * have to be joined in order rather than one replacing the other: losing the
 * second half of an answer would quietly cost the student marks.
 */
export function merge(into, extra) {
  const seen = new Set(into.questions.map((q) => q.number));
  for (const question of extra.questions) {
    if (!seen.has(question.number)) {
      into.questions.push(question);
      seen.add(question.number);
    }
  }

  const byNumber = new Map(
    into.answers.filter((a) => a.question_number).map((a) => [a.question_number, a]),
  );
  for (const answer of extra.answers) {
    const existing = answer.question_number ? byNumber.get(answer.question_number) : null;
    if (!existing) {
      into.answers.push(answer);
      if (answer.question_number) byNumber.set(answer.question_number, answer);
      continue;
    }
    existing.text = `${existing.text}\n${answer.text}`.trim();
    // Keep the lower confidence: the worse-read half is the honest figure.
    existing.confidence = Math.min(existing.confidence, answer.confidence);
    existing.is_illegible = existing.is_illegible || answer.is_illegible;
  }
  return into;
}

/** Read one batch of pages. */
async function extractStep(tx, run) {
  const answerBatches = batchCount(run.answer_pages);
  const onAnswers = run.batch < answerBatches;
  const key = onAnswers ? run.answer_key : run.question_key;
  const offset = (onAnswers ? run.batch : run.batch - answerBatches) * PAGES_PER_CALL;
  const totalPages = onAnswers ? run.answer_pages : run.question_pages;
  const label = onAnswers ? "answer sheet" : "question paper";
  const expect = onAnswers ? (run.combined ? "both" : "answers") : "questions";

  const pages = await renderPages(await storage.get(key), offset, PAGES_PER_CALL);
  const call = await callStructured({
    system: EXTRACT_SYSTEM,
    content: [
      part.text(
        extractMessage({
          pageCount: pages.length,
          expect,
          label,
          firstPage: offset + 1,
          totalPages,
        }),
      ),
      ...pages.map((page) => part.image(page, PAGE_MEDIA_TYPE)),
    ],
    schema: Extraction,
    maxTokens: EXTRACT_TOKENS_PER_PAGE * Math.max(pages.length, 1),
  });

  if (!call.ok) {
    // The run cannot continue: record that so the next poll does not loop
    // forever, then let the error reach the teacher.
    await tx`update runs set status = 'failed' where id = ${run.id}`;
    throw new AppError(
      502,
      call.code ?? "EXTRACTION_FAILED",
      `Could not read the ${label} (pages ${offset + 1}-${offset + pages.length}): ${call.error}`,
    );
  }

  const extraction = merge(
    { questions: run.extraction.questions ?? [], answers: run.extraction.answers ?? [] },
    call.value,
  );
  const batch = run.batch + 1;
  const done = batch >= run.extract_batches;

  const [updated] = await tx`
    update runs set
      extraction = ${tx.json(extraction)},
      batch = ${batch},
      completed_units = completed_units + 1,
      status = ${done ? "grading" : "extracting"}
    where id = ${run.id}
    returning *
  `;

  if (done) {
    const materialised = await materialise(tx, updated);
    return progressOf(materialised, "Questions found. Marking…", "grade");
  }
  return progressOf(
    updated,
    `Reading ${label}, pages ${offset + 1}–${offset + pages.length} of ${totalPages}`,
    "extract",
  );
}

/** Turn the transcription into the questions that will be marked. */
async function materialise(tx, run) {
  const { questions, answers } = run.extraction;
  const warnings = [...(run.warnings ?? [])];

  if (!questions.length) {
    await tx`update runs set status = 'failed' where id = ${run.id}`;
    throw badRequest(
      "No questions could be read from that document. Check the scan is legible, or upload the " +
        "question paper separately.",
    );
  }

  if (questions.some((q) => q.maximum_marks === null)) {
    warnings.push(
      `The paper showed no mark allocation for some questions; ${DEFAULT_MARKS} marks each was ` +
        "assumed. Change any mark below if that is wrong.",
    );
  }
  const unpaired = answers.filter((a) => !a.question_number).length;
  if (unpaired) {
    warnings.push(`${unpaired} answer(s) carried no question number and were not marked.`);
  }

  const byNumber = new Map(
    answers.filter((a) => a.question_number).map((a) => [a.question_number, a]),
  );
  const rows = questions.map((question, order) => {
    const answer = byNumber.get(question.number);
    const text = (answer?.text ?? "").trim();
    return {
      college_id: run.college_id,
      run_id: run.id,
      number: question.number,
      display_order: order,
      text: question.text,
      maximum_marks: question.maximum_marks ?? DEFAULT_MARKS,
      answer_text: text,
      answer_confidence: answer?.confidence ?? null,
      answer_language: answer?.language ?? "unknown",
      is_attempted: Boolean(text),
      is_illegible: Boolean(answer?.is_illegible),
    };
  });

  await tx`insert into questions ${tx(rows)}`;

  const maximum = rows.reduce((total, row) => total + Number(row.maximum_marks), 0);
  const [updated] = await tx`
    update runs set
      maximum_marks = ${maximum},
      warnings = ${tx.json(warnings)},
      -- The bar now covers both halves of the work.
      total_units = total_units + ${rows.length}
    where id = ${run.id}
    returning *
  `;
  return updated;
}

/** Mark exactly one question. */
async function gradeStep(tx, run, user) {
  const [question] = await tx`
    select q.* from questions q
      left join evaluations e on e.question_id = q.id and e.is_current
    where q.run_id = ${run.id} and e.id is null
    order by q.display_order
    limit 1
  `;

  if (!question) {
    const [done] = await tx`
      update runs set status = 'evaluated' where id = ${run.id} returning *
    `;
    return { ...progressOf(done, "Finished", "done"), done: true, percent: 100 };
  }

  const warnings = [...(run.warnings ?? [])];
  const answerText = question.answer_text.trim();
  let evaluation;

  if (!answerText) {
    // Nothing to mark is not the same as a wrong answer, and must never be
    // recorded as one: it scores zero and is flagged for a human to confirm.
    evaluation = {
      awarded_marks: 0,
      status: "needs_review",
      needs_review: true,
      review_reason: "Nothing was found to mark - confirm the student did not answer this.",
      feedback_hindi: "No answer was found for this question.",
    };
  } else {
    const call = await callStructured({
      system: GRADE_SYSTEM + ((await calibration.note(tx, run.college_id)) ?? ""),
      content: gradeMessage({
        questionNumber: question.number,
        questionText: question.text,
        maximumMarks: Number(question.maximum_marks),
        answerText,
        confidence: question.answer_confidence ?? undefined,
        language: question.answer_language,
      }),
      schema: Grade,
    });

    if (!call.ok) {
      warnings.push(`Q${question.number} could not be marked: ${call.error}`);
      evaluation = {
        awarded_marks: 0,
        status: "failed",
        needs_review: true,
        review_reason: String(call.error).slice(0, 1000),
        feedback_hindi: `Marking failed: ${call.error}`,
      };
    } else {
      const grade = call.value;
      const maximum = Number(question.maximum_marks);
      let awarded = grade.awarded_marks;
      // The schema has checked the reply is internally consistent. This
      // checks it against external truth - what the question is actually
      // worth - which the model does not get to decide.
      if (grade.maximum_marks !== maximum) {
        warnings.push(
          `Q${question.number}: model used a maximum of ${grade.maximum_marks}, the paper says ${maximum}`,
        );
      }
      if (awarded > maximum) {
        warnings.push(`Q${question.number}: model awarded ${awarded} of ${maximum}; capped`);
        awarded = maximum;
      }
      evaluation = {
        awarded_marks: Math.round(awarded * 100) / 100,
        status: grade.needs_teacher_review ? "needs_review" : "completed",
        needs_review: grade.needs_teacher_review,
        review_reason: grade.review_reason,
        feedback_hindi: grade.feedback_hindi,
        feedback_english: grade.feedback_english,
        confidence: grade.confidence,
        points: grade.points,
      };
    }
  }

  await tx`
    insert into evaluations ${tx({
      college_id: run.college_id,
      run_id: run.id,
      question_id: question.id,
      created_by: user.id,
      source: "ai",
      status: evaluation.status,
      awarded_marks: evaluation.awarded_marks,
      maximum_marks: question.maximum_marks,
      feedback_hindi: evaluation.feedback_hindi ?? "",
      feedback_english: evaluation.feedback_english ?? "",
      confidence: evaluation.confidence ?? null,
      needs_review: evaluation.needs_review,
      review_reason: evaluation.review_reason ?? "",
      model_id: config.ai.model,
      prompt_version: GRADE_VERSION,
      points: tx.json(evaluation.points ?? []),
    })}
  `;

  const [updated] = await tx`
    update runs set
      completed_units = completed_units + 1,
      warnings = ${tx.json(warnings)}
    where id = ${run.id}
    returning *
  `;
  return progressOf(updated, `Marked question ${question.number}`, "grade");
}

export { EXTRACT_VERSION, GRADE_VERSION };
