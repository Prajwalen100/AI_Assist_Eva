/**
 * The contract the model's output has to meet before it can become a mark.
 *
 * A well-formed number is not a correct one, so this is the arithmetic
 * defence, not a formality: a grade that credits a point without quoting the
 * words that earned it is rejected here and asked for again. Simple mode has
 * no teacher-authored rubric behind it, which makes these checks the only
 * structural guard there is.
 */
import { z } from "zod";

/** Marks are awarded in halves; tolerate float noise and nothing more. */
const EPSILON = 0.011;

/** Prefixes a model may put in front of a question number. */
const PREFIXES = ["question", "प्रश्न", "प्र.", "ques", "q.", "q"];

/** "Q1", "Question 1.", "प्रश्न 1" -> "1". "1(a)" keeps its part. */
export function bareNumber(value) {
  let cleaned = String(value ?? "").trim();
  const lowered = cleaned.toLowerCase();
  for (const prefix of PREFIXES) {
    if (lowered.startsWith(prefix)) {
      cleaned = cleaned.slice(prefix.length).replace(/^[\s.:)-]+/, "");
      break;
    }
  }
  cleaned = cleaned.replace(/[\s.:]+$/, "");
  // Never return nothing: a numberless question cannot be paired with its
  // answer, so the original beats an empty string.
  return cleaned || String(value ?? "").trim();
}

// ----------------------------------------------------------------- extraction

export const ExtractedQuestion = z.object({
  number: z.string().min(1).max(16).transform(bareNumber),
  text: z.string().min(1).max(4000),
  /** Null when the paper prints no allocation; the service fills a default
   *  rather than letting the model invent one. */
  maximum_marks: z.number().min(0).max(200).nullable().default(null),
  confidence: z.number().min(0).max(1).default(0.8),
});

/** What the writer used. "mixed" is normal: a Hindi answer carrying English
 *  technical terms is correct subject vocabulary, not an error. */
const LANGUAGES = ["hindi", "english", "mixed", "unknown"];

export const ExtractedAnswer = z.object({
  /** Null when the script shows no recoverable number. Such answers are
   *  surfaced to the teacher unpaired rather than guessed into a slot. */
  question_number: z.string().max(16).nullable().default(null)
    .transform((value) => (value ? bareNumber(value) : null)),
  text: z.string().max(20000).default(""),
  confidence: z.number().min(0).max(1).default(0.8),
  is_illegible: z.boolean().default(false),
  // Case-folded before it is checked: the model answers "English" as often as
  // "english", and an unrecognised label would otherwise become "unknown" and
  // quietly cost the grading prompt the one hint it has about which language
  // the student's feedback should lead in.
  language: z.string().default("unknown")
    .transform((value) => {
      const label = String(value).trim().toLowerCase();
      return LANGUAGES.includes(label) ? label : "unknown";
    }),
});

export const Extraction = z.object({
  questions: z.array(ExtractedQuestion).max(100).default([]),
  answers: z.array(ExtractedAnswer).max(100).default([]),
  notes: z.string().max(2000).default(""),
});

// -------------------------------------------------------------------- grading

const GradedPoint = z
  .object({
    point: z.string().min(1).max(500),
    credited: z.boolean(),
    /** Verbatim span from the answer. Required when credited. */
    evidence: z.string().max(2000).default(""),
  })
  .refine((p) => !p.credited || p.evidence.trim().length > 0, {
    message: "a credited point must quote the words in the answer that earned it",
  });

export const Grade = z
  .object({
    question_number: z.string().min(1).max(16),
    verdict: z.enum(["correct", "partial", "incorrect", "unanswered"]),
    awarded_marks: z.number().min(0),
    maximum_marks: z.number().min(0),
    points: z.array(GradedPoint).max(20).default([]),
    missing: z.array(z.string()).max(20).default([]),
    feedback_hindi: z.string().max(3000).default(""),
    feedback_english: z.string().max(3000).default(""),
    confidence: z.number().min(0).max(1),
    needs_teacher_review: z.boolean().default(false),
    review_reason: z.string().max(1000).default(""),
  })
  .superRefine((grade, ctx) => {
    const add = (message) => ctx.addIssue({ code: "custom", message });
    if (grade.awarded_marks > grade.maximum_marks + EPSILON) {
      add(`awarded ${grade.awarded_marks} exceeds the maximum ${grade.maximum_marks}`);
    }
    if (grade.verdict === "unanswered" && grade.awarded_marks > EPSILON) {
      add("an unanswered question cannot score marks");
    }
    if (grade.verdict === "correct" && grade.awarded_marks <= 0) {
      add("a correct answer cannot score zero");
    }
    if (grade.needs_teacher_review && !grade.review_reason.trim()) {
      add("needs_teacher_review is set but no reason was given");
    }
  });

/** The JSON Schema handed to the model, derived from the schema it is
 *  validated against so the two cannot drift apart. */
export const jsonSchemaOf = (schema) => z.toJSONSchema(schema, { io: "input" });

/** Validate, returning either the value or the reasons it was rejected. */
export function check(schema, payload) {
  const result = schema.safeParse(payload);
  if (result.success) return { value: result.data, errors: [] };
  return {
    value: null,
    errors: result.error.issues.map(
      (issue) => `${issue.path.join(".") || "root"}: ${issue.message}`,
    ),
  };
}
