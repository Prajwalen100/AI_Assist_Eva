"use client";

/** Everything marked before, newest first. Click one to read it again. */
import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { QuickResult, RunSummary } from "@/lib/types";
import {
  Button, Card, EmptyState, ErrorState, Skeleton,
} from "@/components/ui";

export default function HistoryPage() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [open, setOpen] = useState<QuickResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .runs()
      .then((page) => !cancelled && setRuns(page.items))
      .catch((caught) => !cancelled && setError(caught));
    return () => {
      cancelled = true;
    };
  }, []);

  if (open) {
    return (
      <div className="mx-auto max-w-4xl space-y-5">
        <Button variant="secondary" onClick={() => setOpen(null)}>
          ← Back to history
        </Button>
        <PastResult result={open} />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl">
      <div className="mb-6 animate-fade-up">
        <h1 className="font-display text-2xl font-bold text-ink-900 sm:text-3xl">
          History
        </h1>
        <p className="mt-1 text-sm text-ink-500">
          Everything you have evaluated.
        </p>
      </div>

      {error ? (
        <ErrorState error={error} />
      ) : runs === null ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, index) => (
            <Card key={index}>
              <Skeleton className="h-5 w-1/3" />
              <Skeleton className="mt-3 h-4 w-1/4" />
            </Card>
          ))}
        </div>
      ) : runs.length === 0 ? (
        <EmptyState
          title="Nothing evaluated yet"
          description="Upload a question paper and an answer sheet to get started."
          action={
            <Link href="/evaluate">
              <Button>Evaluate an answer sheet</Button>
            </Link>
          }
        />
      ) : (
        <div className="space-y-3">
          {runs.map((run, index) => (
            <button
              key={run.examination_id}
              type="button"
              onClick={() =>
                api.run(run.examination_id).then(setOpen).catch(setError)
              }
              className="block w-full animate-fade-up text-left"
              style={{ animationDelay: `${Math.min(index, 8) * 50}ms` }}
            >
              <Card interactive>
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0">
                    <p className="truncate font-display text-base font-semibold text-ink-900">
                      {run.title}
                    </p>
                    <p className="mt-0.5 text-xs text-ink-400">
                      {new Date(run.created_at).toLocaleString()} ·{" "}
                      {run.question_count} question
                      {run.question_count === 1 ? "" : "s"}
                      {run.needs_review > 0 && (
                        <span className="text-amber-700">
                          {" "}
                          · {run.needs_review} to check
                        </span>
                      )}
                    </p>
                  </div>
                  <div className="flex items-center gap-4">
                    {run.approved ? (
                      <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
                        Approved
                      </span>
                    ) : (
                      <span className="rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-600/20">
                        Not approved
                      </span>
                    )}
                    <span className="font-display text-xl font-bold tabular-nums text-ink-900">
                      {run.total_awarded}
                      <span className="text-ink-300">
                        {" "}
                        / {run.total_maximum}
                      </span>
                    </span>
                  </div>
                </div>
              </Card>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function PastResult({ result }: { result: QuickResult }) {
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-ink-900">
            {result.title}
          </h1>
          <p className="mt-1 text-sm text-ink-500">
            {result.approved ? "Approved" : "Not approved"}
            {result.created_at &&
              ` · ${new Date(result.created_at).toLocaleString()}`}
          </p>
        </div>
        <p className="font-display text-3xl font-bold tabular-nums text-ink-900">
          {result.total_awarded}
          <span className="text-ink-300"> / {result.total_maximum}</span>
        </p>
      </div>

      <div className="space-y-3">
        {result.questions.map((question) => (
          <Card key={question.question_id}>
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-ink-400">
                  Q{question.question_number}
                </p>
                <p className="mt-1 text-[15px] font-medium text-ink-900">
                  {question.question_text}
                </p>
                {question.feedback && (
                  <p className="mt-2 text-sm leading-relaxed text-ink-600">
                    {question.feedback}
                  </p>
                )}
              </div>
              <p className="shrink-0 font-display text-xl font-bold tabular-nums text-ink-900">
                {question.awarded_marks ?? "—"}
                <span className="text-ink-300"> / {question.maximum_marks}</span>
              </p>
            </div>
          </Card>
        ))}
      </div>
    </>
  );
}
