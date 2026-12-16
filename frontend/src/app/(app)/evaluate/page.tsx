"use client";

/**
 * The product, on one page.
 *
 * Upload a question paper and an answer script - or one file holding both -
 * press Evaluate, read what the AI made of each answer, change anything that
 * is wrong, press Approve.
 *
 * The marks are shown as soon as they exist, but they are not final until a
 * human approves them. That is the one piece of ceremony kept from the full
 * workflow, and it is kept because it is the whole reason to trust the
 * output.
 */
import { useEffect, useRef, useState } from "react";

import { ApiError, api } from "@/lib/api";
import { play } from "@/lib/sound";
import type {
  Calibration, QuestionResult, QuickResult, RunProgress,
} from "@/lib/types";
import { Alert, Button, Card, ErrorState, Input } from "@/components/ui";

export default function EvaluatePage() {
  const [combined, setCombined] = useState(true);
  const [questionPaper, setQuestionPaper] = useState<File | null>(null);
  const [answerSheet, setAnswerSheet] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<QuickResult | null>(null);
  const [progress, setProgress] = useState<RunProgress | null>(null);
  const abort = useRef<AbortController | null>(null);
  const busy = progress !== null;

  const ready = answerSheet !== null && (combined || questionPaper !== null);

  /**
   * Drive the run to completion, one step at a time.
   *
   * The work is split server-side so each request is seconds rather than
   * minutes. The loop just keeps asking for the next unit and repainting
   * the bar, which is what makes a 58-page booklet watchable instead of a
   * blank screen that may or may not still be alive.
   */
  async function run() {
    if (!answerSheet) return;
    setError(null);
    setResult(null);
    const controller = new AbortController();
    abort.current = controller;

    try {
      const started = await api.start({
        answerSheet,
        questionPaper,
        combined,
        title: title.trim() || undefined,
        signal: controller.signal,
      });
      setProgress({ ...started, label: "Opening the document\u2026" });

      const examinationId = started.examination_id;
      if (!examinationId) throw new Error("The run did not start.");

      let latest = started;
      // Bounded so a server that never reports `done` cannot spin forever.
      for (let guard = 0; guard < 500 && !latest.done; guard += 1) {
        if (controller.signal.aborted) return;
        latest = await api.step(examinationId, controller.signal);
        setProgress(latest);
      }

      setResult(await api.run(examinationId));
      play("done");
    } catch (caught) {
      if ((caught as Error)?.name !== "AbortError") {
        setError(caught);
        play("problem");
      }
    } finally {
      if (abort.current === controller) {
        abort.current = null;
        setProgress(null);
      }
    }
  }

  function cancel() {
    abort.current?.abort();
    abort.current = null;
    setProgress(null);
  }

  function reset() {
    cancel();
    setResult(null);
    setError(null);
    setQuestionPaper(null);
    setAnswerSheet(null);
    setTitle("");
  }

  if (result) {
    return <Results result={result} onChange={setResult} onReset={reset} />;
  }

  return (
    <div className="mx-auto max-w-3xl">
      <div className="mb-8 animate-fade-up text-center">
        <h1 className="font-display text-3xl font-bold text-ink-900 sm:text-4xl">
          Evaluate an answer sheet
        </h1>
        <p className="mx-auto mt-3 max-w-xl text-[15px] text-ink-500">
          Upload the paper and the student&rsquo;s script. The AI reads both,
          marks each answer against the question, and shows you why.
        </p>
      </div>

      <Card className="animate-fade-up" style={{ animationDelay: "60ms" }}>
        <div className="space-y-6">
          {/* ------------------------------------------------ the choice */}
          <div className="flex flex-col gap-2 rounded-xl bg-ink-50 p-1.5 sm:flex-row">
            <ModeButton
              active={combined}
              onClick={() => setCombined(true)}
              title="One file"
              detail="Questions and answers together"
            />
            <ModeButton
              active={!combined}
              onClick={() => setCombined(false)}
              title="Two files"
              detail="Question paper, then the script"
            />
          </div>

          {!combined && (
            <FileField
              label="Question paper"
              hint="The printed paper. PDF, JPG or PNG."
              file={questionPaper}
              onPick={setQuestionPaper}
            />
          )}

          <FileField
            label={combined ? "Question paper and answers" : "Answer sheet"}
            hint={
              combined
                ? "One file containing the questions and the student's answers."
                : "The student's handwritten script."
            }
            file={answerSheet}
            onPick={setAnswerSheet}
          />

          <label className="block">
            <span className="block text-sm font-medium text-ink-700">
              Name this evaluation{" "}
              <span className="font-normal text-ink-400">(optional)</span>
            </span>
            <div className="mt-1.5">
              <Input
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="Sociology mid-term — Rahul Verma"
              />
            </div>
          </label>

          {error ? <ErrorState error={error} onRetry={run} /> : null}

          {progress ? (
            <Progress progress={progress} onCancel={cancel} />
          ) : (
            <Button
              onClick={run}
              disabled={!ready}
              className="w-full py-3 text-base"
            >
              Evaluate
            </Button>
          )}
        </div>
      </Card>

      <LearningNote />
    </div>
  );
}

/**
 * What the system has learned from this teacher's corrections.
 *
 * Shown because a loop that silently changes how marking works is a loop
 * nobody can audit. It reports the measurement, including when there is no
 * improvement to report.
 */
function LearningNote() {
  const [state, setState] = useState<Calibration | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .calibration()
      .then((value) => !cancelled && setState(value))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  if (!state || state.corrections === 0) return null;

  return (
    <div className="mt-5 animate-fade-up rounded-2xl border border-white/70 bg-white/50 px-5 py-4 text-sm backdrop-blur">
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-50 text-brand-600">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            className="h-3.5 w-3.5"
            aria-hidden
          >
            <path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1" />
          </svg>
        </span>
        <span className="font-medium text-ink-800">
          {state.active
            ? `Marking to your standard, from ${state.corrections} correction${
                state.corrections === 1 ? "" : "s"
              }`
            : `Learning your standard — ${state.needed} more correction${
                state.needed === 1 ? "" : "s"
              } needed`}
        </span>
      </div>

      <p className="mt-1.5 text-ink-500">
        {state.active && state.bias_per_10 !== 0 && (
          <>
            Left alone the AI marks about{" "}
            <strong className="font-medium text-ink-700">
              {Math.abs(state.bias_per_10)} marks per 10{" "}
              {state.bias_per_10 > 0 ? "more generously" : "more harshly"}
            </strong>{" "}
            than you; it now corrects for that.{" "}
          </>
        )}
        {state.trend.note}
      </p>
    </div>
  );
}

/**
 * The progress bar.
 *
 * Shows the actual unit of work in progress ("Reading pages 7-9 of 58",
 * "Marked question 4") rather than a spinner, because the honest answer to
 * "is this still working?" is what it is doing right now. Determinate once
 * the totals are known; the bar never goes backwards, because a retreating
 * bar reads as a failure.
 */
function Progress({
  progress,
  onCancel,
}: {
  progress: RunProgress;
  onCancel: () => void;
}) {
  const percent = Math.max(2, progress.percent);
  return (
    <div className="animate-fade-up space-y-3">
      <div className="flex items-end justify-between gap-3">
        <p className="text-sm font-medium text-ink-800">{progress.label}</p>
        <p className="shrink-0 text-xs tabular-nums text-ink-400">
          {progress.total > 0
            ? `${progress.completed} of ${progress.total}`
            : "starting"}
        </p>
      </div>

      <div
        className="h-2 w-full overflow-hidden rounded-full bg-ink-100"
        role="progressbar"
        aria-valuenow={progress.percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Evaluation progress"
      >
        <div
          className="h-full rounded-full bg-brand-500 transition-all duration-500 ease-out"
          style={{ width: `${percent}%` }}
        />
      </div>

      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-ink-400">
          {progress.phase === "extract"
            ? "Reading the pages. Marking starts once the questions are known."
            : "Marking each answer against its question."}
        </p>
        <button
          type="button"
          onClick={onCancel}
          className="shrink-0 text-xs font-medium text-ink-400 transition-colors hover:text-ink-700"
        >
          Stop
        </button>
      </div>
    </div>
  );
}

function ModeButton({
  active,
  onClick,
  title,
  detail,
}: {
  active: boolean;
  onClick: () => void;
  title: string;
  detail: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`flex-1 rounded-lg px-4 py-3 text-left transition-all duration-200 ${
        active
          ? "bg-white shadow-soft"
          : "text-ink-500 hover:bg-white/60"
      }`}
    >
      <span
        className={`block text-sm font-semibold ${
          active ? "text-ink-900" : "text-ink-600"
        }`}
      >
        {title}
      </span>
      <span className="mt-0.5 block text-xs text-ink-400">{detail}</span>
    </button>
  );
}

function FileField({
  label,
  hint,
  file,
  onPick,
}: {
  label: string;
  hint: string;
  file: File | null;
  onPick: (file: File | null) => void;
}) {
  const input = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  return (
    <div>
      <span className="block text-sm font-medium text-ink-700">{label}</span>
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          const dropped = event.dataTransfer.files?.[0];
          if (dropped) {
            onPick(dropped);
            play("upload");
          }
        }}
        className={`mt-1.5 rounded-xl border-2 border-dashed p-5 text-center transition-all duration-200 ${
          dragging
            ? "border-brand-400 bg-brand-50"
            : file
              ? "border-emerald-200 bg-emerald-50/50"
              : "border-ink-200 bg-ink-50/40 hover:border-ink-300"
        }`}
      >
        <input
          ref={input}
          type="file"
          accept="application/pdf,image/png,image/jpeg"
          className="sr-only"
          onChange={(event) => {
            const picked = event.target.files?.[0] ?? null;
            onPick(picked);
            if (picked) play("upload");
          }}
        />
        {/* The entire dashed area is the target on touch: a 20px text link
            is not something you can reliably hit with a thumb. */}
        {file ? (
          <div className="flex items-center justify-center gap-3">
            <span className="truncate text-sm font-medium text-ink-800">
              {file.name}
            </span>
            <span className="shrink-0 text-xs text-ink-400">
              {(file.size / 1024 / 1024).toFixed(1)} MB
            </span>
            <button
              type="button"
              onClick={() => onPick(null)}
              className="shrink-0 rounded-md px-2 py-1 text-xs font-medium text-ink-500 transition-colors hover:bg-white hover:text-ink-800"
            >
              Remove
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => input.current?.click()}
            className="-m-5 flex w-[calc(100%+2.5rem)] flex-col items-center gap-1 p-5"
          >
            <span className="text-sm">
              <span className="font-medium text-brand-600">Choose a file</span>
              <span className="text-ink-400"> or drop it here</span>
            </span>
            <span className="text-xs text-ink-400">{hint}</span>
          </button>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ results */

function Results({
  result,
  onChange,
  onReset,
}: {
  result: QuickResult;
  onChange: (next: QuickResult) => void;
  onReset: () => void;
}) {
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function approve() {
    setApproving(true);
    setError(null);
    try {
      onChange(await api.approve(result.examination_id));
      play("approve");
    } catch (caught) {
      setError(caught);
      play("problem");
    } finally {
      setApproving(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {/* ------------------------------------------------------- summary */}
      <div className="animate-fade-up">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="font-display text-2xl font-bold text-ink-900">
              {result.title}
            </h1>
            <p className="mt-1 text-sm text-ink-500">
              {result.questions.length} question
              {result.questions.length === 1 ? "" : "s"} marked
              {result.needs_review > 0 && (
                <>
                  {" · "}
                  <span className="font-medium text-amber-700">
                    {result.needs_review} to check
                  </span>
                </>
              )}
            </p>
          </div>
          <div className="text-right">
            <p className="font-display text-3xl font-bold tabular-nums text-ink-900">
              {result.total_awarded}
              <span className="text-ink-300"> / {result.total_maximum}</span>
            </p>
            <p className="text-sm text-ink-400">{result.percentage}%</p>
          </div>
        </div>
      </div>

      {result.warnings.length > 0 && (
        <Alert tone="warning" title="Worth knowing">
          <ul className="list-disc space-y-1 pl-4">
            {result.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </Alert>
      )}

      {result.approved ? (
        <Alert tone="success" title="Approved">
          These marks are final. They were checked and approved by a teacher.
        </Alert>
      ) : (
        <Alert tone="info">
          <span className="font-medium">These marks are not final yet.</span>{" "}
          Change anything that is wrong, then approve.
        </Alert>
      )}

      {/* ------------------------------------------------------ questions */}
      <div className="space-y-4">
        {result.questions.map((question, index) => (
          <QuestionCard
            key={question.question_id}
            question={question}
            index={index}
            locked={result.approved}
            onUpdated={onChange}
          />
        ))}
      </div>

      {error ? <ErrorState error={error} /> : null}

      {/* -------------------------------------------------------- actions */}
      <div className="flex flex-wrap items-center gap-3 pb-4">
        {!result.approved && (
          <Button onClick={approve} loading={approving} className="px-6">
            Approve these marks
          </Button>
        )}
        <Button variant="secondary" onClick={onReset}>
          Evaluate another
        </Button>
      </div>
    </div>
  );
}

const VERDICTS: Record<
  string,
  { label: string; className: string; mark: string }
> = {
  correct: {
    label: "Correct",
    className: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
    mark: "✓",
  },
  partial: {
    label: "Partly correct",
    className: "bg-amber-50 text-amber-800 ring-amber-600/20",
    mark: "~",
  },
  incorrect: {
    label: "Incorrect",
    className: "bg-red-50 text-red-700 ring-red-600/20",
    mark: "✕",
  },
  // Deliberately not red: not answering is not the same as answering wrongly.
  unanswered: {
    label: "No answer found",
    className: "bg-ink-100 text-ink-600 ring-ink-500/20",
    mark: "—",
  },
  error: {
    label: "Could not mark",
    className: "bg-ink-100 text-ink-600 ring-ink-500/20",
    mark: "!",
  },
  pending: {
    label: "Pending",
    className: "bg-ink-100 text-ink-600 ring-ink-500/20",
    mark: "·",
  },
};

function QuestionCard({
  question,
  index,
  locked,
  onUpdated,
}: {
  question: QuestionResult;
  index: number;
  locked: boolean;
  onUpdated: (next: QuickResult) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(String(question.awarded_marks ?? 0));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showWorking, setShowWorking] = useState(false);
  const [showOther, setShowOther] = useState(false);

  // The feedback the API did not pick, so a teacher can read either.
  const other =
    question.feedback === question.feedback_hindi
      ? question.feedback_english
      : question.feedback_hindi;

  const verdict = VERDICTS[question.verdict] ?? VERDICTS.pending;

  async function save() {
    const marks = Number(value);
    if (Number.isNaN(marks) || marks < 0 || marks > question.maximum_marks) {
      setError(`Enter a number between 0 and ${question.maximum_marks}.`);
      return;
    }
    if (!question.answer_id) return;
    setSaving(true);
    setError(null);
    try {
      onUpdated(await api.amendMark(question.answer_id, marks));
      setEditing(false);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Could not save that.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card
      className="animate-fade-up"
      style={{ animationDelay: `${Math.min(index, 6) * 60}ms` }}
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5">
            <span className="font-display text-sm font-semibold text-ink-400">
              Q{question.question_number}
            </span>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${verdict.className}`}
            >
              <span aria-hidden>{verdict.mark}</span>
              {verdict.label}
            </span>
            {question.amended_by_teacher && (
              <span className="rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-medium text-brand-700 ring-1 ring-inset ring-brand-600/20">
                Your mark
              </span>
            )}
          </div>
          <p className="mt-2 text-[15px] font-medium leading-snug text-ink-900">
            {question.question_text}
          </p>
        </div>

        {/* ------------------------------------------------------- marks */}
        <div className="shrink-0 text-right">
          {editing ? (
            <div className="flex items-center gap-2">
              <Input
                autoFocus
                value={value}
                onChange={(event) => setValue(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") save();
                  if (event.key === "Escape") setEditing(false);
                }}
                className="w-20 text-right tabular-nums"
                inputMode="decimal"
              />
              <span className="text-sm text-ink-400">
                / {question.maximum_marks}
              </span>
              <Button onClick={save} loading={saving} className="px-3 py-1.5">
                Save
              </Button>
            </div>
          ) : (
            <button
              type="button"
              disabled={locked || !question.answer_id}
              onClick={() => {
                setValue(String(question.awarded_marks ?? 0));
                setEditing(true);
              }}
              className="group rounded-lg px-2 py-1 transition-colors enabled:hover:bg-ink-50 disabled:cursor-default"
            >
              <span className="font-display text-2xl font-bold tabular-nums text-ink-900">
                {question.awarded_marks ?? "—"}
                <span className="text-ink-300">
                  {" "}
                  / {question.maximum_marks}
                </span>
              </span>
              {!locked && question.answer_id && (
                <span className="block text-[11px] text-ink-400 opacity-0 transition-opacity group-hover:opacity-100">
                  click to change
                </span>
              )}
            </button>
          )}
          {error && <p className="mt-1 text-xs text-red-600">{error}</p>}
        </div>
      </div>

      {question.needs_teacher_review && question.review_reason && (
        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <span className="font-semibold">Check this one: </span>
          {question.review_reason}
        </div>
      )}

      <div className="mt-4 space-y-3 border-t border-ink-100 pt-4">
        <Section label="What the student wrote">
          <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink-700">
            {question.answer_text || (
              <span className="italic text-ink-400">
                Nothing was found for this question.
              </span>
            )}
          </p>
        </Section>

        {question.feedback && (
          <Section label="Why this mark">
            <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink-700">
              {showOther ? other : question.feedback}
            </p>
            {other && other !== question.feedback && (
              <button
                type="button"
                onClick={() => setShowOther((open) => !open)}
                className="mt-1.5 text-xs font-medium text-brand-600 transition-colors hover:text-brand-700"
              >
                {showOther ? "Show original" : "Read in the other language"}
              </button>
            )}
          </Section>
        )}

        {question.points.length > 0 && (
          <div>
            <button
              type="button"
              onClick={() => setShowWorking((open) => !open)}
              className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-400 transition-colors hover:text-brand-600"
            >
              {showWorking ? "Hide" : "Show"} the working ·{" "}
              {question.points.filter((p) => p.credited).length}/
              {question.points.length} points credited
            </button>
            {showWorking && (
              <ul className="mt-3 space-y-2">
                {question.points.map((point, pointIndex) => (
                  <li
                    key={pointIndex}
                    className="animate-fade-up rounded-lg bg-ink-50/70 px-3 py-2 text-sm"
                    style={{ animationDelay: `${pointIndex * 40}ms` }}
                  >
                    <span
                      className={
                        point.credited
                          ? "font-medium text-emerald-700"
                          : "font-medium text-ink-400"
                      }
                    >
                      {point.credited ? "✓" : "✕"} {point.point}
                    </span>
                    {point.evidence && (
                      <p className="mt-1 border-l-2 border-ink-200 pl-2 text-ink-500">
                        &ldquo;{point.evidence}&rdquo;
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

function Section({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <p className="mb-1 text-xs font-semibold uppercase tracking-[0.08em] text-ink-400">
        {label}
      </p>
      {children}
    </div>
  );
}
