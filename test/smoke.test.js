/**
 * The checks worth having without a database or a network.
 *
 * `node --test`. They cover the places where a mistake becomes a wrong mark
 * rather than a crash: the contract the model's reply has to meet, how
 * fragments of one answer are joined across a page break, how a verdict is
 * derived, and whether a session token can be forged.
 */
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { test } from "node:test";

process.env.DATABASE_URL ??= "postgresql://test:test@127.0.0.1:5432/test";
process.env.SECRET_KEY ??= "test-secret-key-for-the-suite-only";

const { Extraction, Grade, bareNumber, check } = await import("../src/schemas.js");
const { hashPassword, issueToken, readToken, verifyPassword } = await import("../src/auth.js");
const { verdictOf, wroteInHindi } = await import("../src/results.js");
const { merge } = await import("../src/runner.js");

// ------------------------------------------------------------- the contract

test("a credited point must quote the words that earned it", () => {
  const { errors } = check(Grade, {
    question_number: "1", verdict: "partial", awarded_marks: 4, maximum_marks: 10,
    confidence: 0.8, points: [{ point: "Defines motivation", credited: true, evidence: "  " }],
  });
  assert.match(errors.join(" "), /earned it/);
});

test("a mark cannot exceed the question's maximum", () => {
  const { errors } = check(Grade, {
    question_number: "1", verdict: "correct", awarded_marks: 12, maximum_marks: 10, confidence: 0.9,
  });
  assert.match(errors.join(" "), /exceeds the maximum/);
});

test("an unanswered question cannot score marks", () => {
  const { errors } = check(Grade, {
    question_number: "1", verdict: "unanswered", awarded_marks: 3, maximum_marks: 10, confidence: 0.5,
  });
  assert.match(errors.join(" "), /cannot score marks/);
});

test("needs_teacher_review without a reason is rejected", () => {
  const { errors } = check(Grade, {
    question_number: "1", verdict: "partial", awarded_marks: 5, maximum_marks: 10,
    confidence: 0.4, needs_teacher_review: true,
  });
  assert.match(errors.join(" "), /no reason/);
});

test("a question with no printed allocation stays null, never invented", () => {
  const { value } = check(Extraction, { questions: [{ number: "3", text: "Explain anomie." }] });
  assert.equal(value.questions[0].maximum_marks, null);
});

test("question numbers are normalised the same way on both sides", () => {
  // "Q1" against "1" would leave the answer unpaired and the question unmarked.
  for (const written of ["Q1", "Question 1.", "प्रश्न 1", "q.1", "1"]) {
    assert.equal(bareNumber(written), "1", written);
  }
  assert.equal(bareNumber("1(a)"), "1(a)");
});

// ------------------------------------------------------------------ merging

test("an answer split across a page break is joined, not replaced", () => {
  const merged = merge(
    { questions: [], answers: [{ question_number: "2", text: "first half", confidence: 0.9, is_illegible: false }] },
    { questions: [], answers: [{ question_number: "2", text: "second half", confidence: 0.4, is_illegible: true }] },
  );
  assert.equal(merged.answers.length, 1);
  assert.equal(merged.answers[0].text, "first half\nsecond half");
  // The worse-read half is the honest figure.
  assert.equal(merged.answers[0].confidence, 0.4);
  assert.equal(merged.answers[0].is_illegible, true);
});

test("a question repeated on a continuation page is not duplicated", () => {
  const merged = merge(
    { questions: [{ number: "1", text: "Explain anomie." }], answers: [] },
    { questions: [{ number: "1", text: "Explain anomie." }], answers: [] },
  );
  assert.equal(merged.questions.length, 1);
});

// ----------------------------------------------------------------- verdicts

test("an unattempted question is not marked wrong", () => {
  // Both score zero; they are not the same claim about the student.
  assert.equal(verdictOf({ awarded_marks: 0, maximum_marks: 10, is_attempted: false, status: "needs_review" }), "unanswered");
  assert.equal(verdictOf({ awarded_marks: 0, maximum_marks: 10, is_attempted: true, status: "completed" }), "incorrect");
});

test("the verdict follows the mark, so an amendment moves the tick with it", () => {
  const row = (awarded) => ({ awarded_marks: awarded, maximum_marks: 10, is_attempted: true, status: "completed" });
  assert.equal(verdictOf(row(10)), "correct");
  assert.equal(verdictOf(row(9)), "correct");
  assert.equal(verdictOf(row(5)), "partial");
  assert.equal(verdictOf(row(1)), "incorrect");
});

test("feedback follows the language the student actually wrote in", () => {
  assert.equal(wroteInHindi("अभिप्रेरणा एक प्रक्रिया है"), true);
  // An English answer citing one Hindi term is an English answer.
  assert.equal(wroteInHindi("Motivation is a process, or अभिप्रेरणा"), false);
  // Nothing to go on: Hindi is the house default.
  assert.equal(wroteInHindi(""), true);
});

// ----------------------------------------------------------------- sessions

test("a password verifies only against itself", async () => {
  const stored = await hashPassword("a-long-enough-password");
  assert.equal(await verifyPassword("a-long-enough-password", stored), true);
  assert.equal(await verifyPassword("a-long-enough-passwore", stored), false);
  assert.equal(await verifyPassword("x", "not-a-hash"), false);
});

test("a tampered token is refused", () => {
  const token = issueToken({ id: "u1", college_id: "c1", email: "t@example.edu" });
  assert.equal(readToken(token).sub, "u1");

  const [header, payload, signature] = token.split(".");
  const forged = Buffer.from(JSON.stringify({ sub: "u2", college: "c2", exp: 9e9 })).toString("base64url");
  assert.throws(() => readToken(`${header}.${forged}.${signature}`), /Sign in again/);
});

test("an expired token is refused", () => {
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify({ sub: "u1", exp: 1 })).toString("base64url");
  const signature = createHmac("sha256", process.env.SECRET_KEY).update(`${header}.${payload}`).digest("base64url");
  assert.throws(() => readToken(`${header}.${payload}.${signature}`), /expired/);
});

test("a capitalised language label is understood, not discarded", () => {
  // The model answers "English" as often as "english"; losing it would cost
  // the grading prompt its only hint about which language to lead in.
  const { value } = check(Extraction, {
    answers: [{ question_number: "1", text: "x", language: "English" }],
  });
  assert.equal(value.answers[0].language, "english");
});
